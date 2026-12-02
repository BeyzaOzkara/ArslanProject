import json
from decimal import Decimal

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.serializers.json import DjangoJSONEncoder
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Max
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.html import escape
from django.views.decorators.http import require_GET, require_http_methods
from guardian.shortcuts import get_objects_for_user, get_users_with_perms

from .models import Notification, YudaForm
from .yuda_offer_forms import CURRENCIES, CandidateFormSet, validate_selection
from .yuda_offer_models import (
    BolsterCatalogPrice, BolsterSize, DieCandidate, DieCatalogPrice, DieSize, YudaOffer, YudaOfferEvent,
)
from .yuda_offer_pdf import build_offer_pdf

KALIPHANE = 'Kaliphane Bolumu'
SALES = {'Yurt Ici Satis Bolumu', 'Yurt Disi Satis Bolumu'}
S = YudaOffer.Status
OPEN = {S.READY, S.REVISED, S.SENT, S.PARTIAL}
ACTIONS = {
    'send': ('Satış', 'Müşteriye iletildi', {S.READY, S.REVISED}),
    'question': ('Satış', 'Kalıphaneye soru sor', OPEN),
    'revision': ('Satış', 'Revizyon iste', OPEN),
    'answer': ('Kalıphane', 'Talebi yanıtla', {S.WAITING}),
    'decision': ('Satış', 'Müşteri kararlarını kaydet', {S.SENT, S.PARTIAL}),
    'cancel': ('Satış', 'Teklifi iptal et', OPEN | {S.WAITING}),
    'discard': ('Kalıphane', 'Taslağı iptal et', {S.DRAFT}),
    'comment': ('', 'Yorum ekle', set(S.values)),
}


def access(user, queryset):
    return get_objects_for_user(user, 'ArslanTakipApp.gorme_yuda', queryset)


def roles(user):
    names = set(user.groups.values_list('name', flat=True))
    result = {''}
    if KALIPHANE in names:
        result.add('Kalıphane')
    if names & SALES:
        result.add('Satış')
    return result


def offers_by_revision(yuda):
    return list(yuda.offers.defer('pdf').order_by('-number', '-revision'))


def summary(candidates, offers):
    candidates = list(candidates)
    rejected = sum(c.technical == DieCandidate.Technical.REJECTED for c in candidates)
    approved = sum(c.technical == DieCandidate.Technical.APPROVED for c in candidates)
    pending = len(candidates) - approved - rejected
    latest = {}
    for offer in offers:
        latest.setdefault(offer.number, offer)
    decisions = [decision for offer in latest.values() if offer.status != S.CANCELLED
                 for decision in offer.decisions.values()]
    commercial_rejected = decisions.count('reject')
    return {
        'total': len(candidates), 'approved': approved, 'rejected': rejected, 'pending': pending,
        'technical_rate': round(100 * rejected / (approved + rejected), 1) if approved + rejected else None,
        'commercial_rejected': commercial_rejected,
        'commercial_rate': round(100 * commercial_rejected / len(decisions), 1) if decisions else None,
    }


def list_summaries(ids):
    result = {}
    for yuda_id, state, count in (DieCandidate.objects.filter(yuda_id__in=ids)
                                   .values_list('yuda_id', 'technical').annotate(count=Count('pk'))):
        result.setdefault(yuda_id, {})[state] = count
    seen = set()
    offers = YudaOffer.objects.filter(yuda_id__in=ids).only('yuda_id', 'number', 'status').order_by(
        'yuda_id', '-number', '-revision')
    for offer in offers:
        key = (offer.yuda_id, offer.number)
        if key not in seen:
            seen.add(key)
            result.setdefault(offer.yuda_id, {}).setdefault('offers', []).append(
                f'{offer.get_status_display()} · {offer.expected_action}')
    return result


def offer_detail_context(user, yuda):
    if yuda.Silindi or not access(user, YudaForm.objects.filter(pk=yuda.pk)).exists():
        return {}
    candidates = yuda.die_candidates.select_related('die', 'bolster').order_by('pk')
    return {'offer_panel': offer_page_context(yuda, roles(user), candidates)}


def event(yuda, actor, action, offer=None, note='', before='', notify=False):
    YudaOfferEvent.objects.create(yuda=yuda, actor=actor, action=action, note=note, offer=offer,
                                  from_status=before, to_status=offer.status if offer else '')
    if notify:
        recipients = get_users_with_perms(yuda, only_with_perms_in=['gorme_yuda']).filter(is_active=True).exclude(pk=actor.pk)
        notifications = Notification.objects.bulk_create([
            Notification(user=user, subject='YUDA Teklif', message=f'{offer.reference} · {action}',
                         where_id=yuda.pk, new_made_by=actor, col_marked='#E9ECEF')
            for user in recipients
        ])
        for notification in notifications:
            transaction.on_commit(
                lambda n=notification: publish_notification(n, actor), robust=True,
            )


def publish_notification(notification, actor):
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)(f'notifications_{notification.user_id}', {
        'type': 'send_notification',
        'notification': {
            'id': notification.pk, 'subject': notification.subject, 'message': notification.message,
            'made_by': str(escape(actor.get_full_name() or actor.username)),
            'where_id': notification.where_id, 'is_read': notification.is_read,
            'timestamp': timezone.template_localtime(notification.timestamp).strftime('%d-%m-%Y %H:%M'),
            'is_marked': notification.is_marked,
        },
    })


def new_draft(yuda, actor):
    number = (yuda.offers.aggregate(last=Max('number'))['last'] or 0) + 1
    offer = YudaOffer.objects.create(yuda=yuda, number=number)
    event(yuda, actor, 'Taslak oluşturuldu', offer)
    return offer


def snapshot_row(candidate):
    def value(attribute):
        field = getattr(candidate, attribute)
        return str(field) if field is not None else None

    return {
        'id': str(candidate.pk), 'drawing': candidate.drawing,
        'kind': candidate.get_kind_display(), 'figures': candidate.figures,
        'die': str(candidate.die), 'bolster': str(candidate.bolster) if candidate.bolster_id else None,
        'press': candidate.die.press, 'diameter': str(candidate.die.diameter),
        'length': str(candidate.die.length), 'ring': (
            str(candidate.die.ring) if candidate.die.ring is not None else None),
        'bolster_diameter': str(candidate.bolster.diameter) if candidate.bolster_id else None,
        'bolster_length': str(candidate.bolster.length) if candidate.bolster_id else None,
        'bolster_ring': str(candidate.bolster.ring) if candidate.bolster_id and candidate.bolster.ring is not None else None,
        'category': candidate.category, 'description': candidate.description, 'weight': value('weight'),
        'die_list_price': value('die_list_price'), 'bolster_list_price': value('bolster_list_price'),
        'die_price': value('die_price'), 'bolster_price': value('bolster_price'), 'total': value('total'),
    }


def issue(yuda, actor, post, candidates, row_currencies=None):
    by_id = {str(candidate.pk): candidate for candidate in candidates}
    keys = set(post.getlist('selected') if row_currencies is None else row_currencies)
    selected = [candidate for key, candidate in by_id.items() if key in keys]
    if keys - by_id.keys():
        raise ValidationError('Seçili kalıp bu YUDA’ya ait değil.')
    validate_selection(by_id, selected)
    if row_currencies is None:
        row_currencies = dict.fromkeys(keys, post.get('currency'))
    if any(currency not in CURRENCIES for currency in row_currencies.values()):
        raise ValidationError('Seçili her kalıp için para birimini seçin.')
    target = post.get('target', '')
    if target and (not target.isascii() or not target.isdecimal() or len(target) > 18):
        raise ValidationError('Geçersiz teklif seçimi.')
    previous = None
    if not target:
        offer = new_draft(yuda, actor)
    else:
        offer = get_object_or_404(yuda.offers, pk=target)
        if yuda.offers.filter(number=offer.number, revision__gt=offer.revision).exists():
            raise ValidationError('Güncel revizyonu seçin.')
        if offer.status == S.WAITING and offer.request_kind == 'revision':
            previous = offer
            offer = YudaOffer(yuda=yuda, number=previous.number, revision=previous.revision + 1)
        elif offer.status != S.DRAFT:
            raise ValidationError('Taslak veya açık revizyon talebi seçin.')
    before = offer.status
    offer.status = S.REVISED if previous else S.READY
    totals = {}
    rows = []
    for candidate in selected:
        currency = row_currencies[str(candidate.pk)]
        rows.append({**snapshot_row(candidate), 'currency': currency})
        totals[currency] = totals.get(currency, Decimal('0.00')) + candidate.total
    offer.snapshot = {
        'reference': offer.reference, 'yuda': yuda.YudaNo or yuda.pk,
        'customer': yuda.MusteriFirmaAdi or '', 'currency': currency,
        'date': timezone.template_localtime(timezone.now()).date().isoformat(), 'rows': rows,
        'totals': {code: str(total) for code, total in totals.items()},
    }
    if len(totals) == 1:
        currency, total = next(iter(totals.items()))
        offer.snapshot.update(currency=currency, total=str(total))
    offer.pdf = build_offer_pdf(offer.snapshot)
    offer.save()
    if previous:
        previous.status = S.CANCELLED
        previous.save(update_fields=['status'])
        event(yuda, actor, 'Yeni revizyon oluşturuldu', previous, offer.reference, S.WAITING)
    event(yuda, actor, offer.get_status_display(), offer, before=before, notify=True)


def apply_decisions(offer, post):
    decisions = {}
    for row in offer.snapshot['rows']:
        value = post.get(f"decision_{row['id']}", '')
        if value not in {'', 'accept', 'reject'}:
            raise ValidationError('Geçersiz müşteri kararı.')
        if value:
            decisions[row['id']] = value
    if not decisions:
        raise ValidationError('En az bir kalıp için karar seçin.')
    offer.decisions = decisions
    accepted = list(decisions.values()).count('accept')
    count = len(offer.snapshot['rows'])
    if accepted == count:
        return S.ACCEPTED
    if not accepted and len(decisions) == count:
        return S.REJECTED
    return S.PARTIAL if accepted else S.SENT


def act(yuda, actor, user_roles, action, post):
    role, label, states = ACTIONS[action]
    offer_id = post.get('offer', '')
    if not offer_id.isascii() or not offer_id.isdecimal() or len(offer_id) > 18:
        raise ValidationError('Geçersiz teklif seçimi.')
    offer = get_object_or_404(yuda.offers, pk=offer_id)
    if role not in user_roles:
        raise PermissionDenied
    if offer.status not in states:
        raise ValidationError('Teklif durumu değişti. Sayfayı yenileyin.')
    note = post.get('note', '').strip()
    if len(note) > 2000 or (action in {'question', 'revision', 'answer', 'comment'} and not note):
        raise ValidationError('Açıklama veya yorum girin (en çok 2000 karakter).')
    before = offer.status
    if action in {'question', 'revision'}:
        offer.resume_status, offer.request_kind, offer.status = before, action, S.WAITING
    elif action == 'answer' and offer.request_kind == 'question':
        offer.status, offer.resume_status, offer.request_kind = offer.resume_status, '', ''
    elif action == 'send':
        offer.status = S.SENT
    elif action in {'cancel', 'discard'}:
        offer.status = S.CANCELLED
    elif action == 'decision':
        offer.status = apply_decisions(offer, post)
        changes = [f"{row['drawing']}: " + {'accept': 'Kabul', 'reject': 'Ret', None: 'Bekliyor'}[
            offer.decisions.get(row['id'])] for row in offer.snapshot['rows']]
        note = '\n'.join(filter(None, [note, *changes]))
    if action != 'comment':
        offer.save(update_fields=['status', 'resume_status', 'request_kind', 'decisions'])
    event(yuda, actor, label, offer, note, before, notify=True)


def grid_version(yuda_id, candidates):
    offer_versions = list(YudaOffer.objects.filter(yuda_id=yuda_id).order_by('pk')
                          .values_list('pk', 'status', 'request_kind'))
    data = json.dumps([yuda_id, list(candidates.values()), offer_versions],
                      cls=DjangoJSONEncoder, sort_keys=True)
    return salted_hmac('yuda-candidate-grid', data, algorithm='sha256').hexdigest()


def catalog_data():
    return {
        'dies': list(DieSize.objects.filter(active=True).order_by('press', 'diameter', 'length')
                     .values('id', 'press', 'diameter', 'length', 'ring')),
        'bolsters': list(BolsterSize.objects.filter(active=True, die__active=True).order_by('diameter', 'length')
                         .values('id', 'die_id', 'diameter', 'length', 'ring')),
        'diePrices': list(DieCatalogPrice.objects.exclude(price=None)
                          .values('die_id', 'kind', 'category', 'price')),
        'bolsterPrices': list(BolsterCatalogPrice.objects.exclude(price=None).values('bolster_id', 'price')),
    }


@login_required
@require_http_methods(['GET', 'POST'])
def offers_page(request, yuda_id):
    yuda = get_object_or_404(access(request.user, YudaForm.objects.exclude(Silindi=True)), pk=yuda_id)
    user_roles = roles(request.user)
    edit = 'Kalıphane' in user_roles
    candidates = yuda.die_candidates.select_related('die', 'bolster').order_by('pk')
    formset = CandidateFormSet(queryset=candidates)
    target = ''
    if request.method == 'POST':
        action = request.POST.get('action')
        grid_actions = {'save', 'draft', 'issue', 'save_offer'}
        if action not in grid_actions | ACTIONS.keys():
            raise PermissionDenied
        try:
            with transaction.atomic():
                yuda = get_object_or_404(YudaForm.objects.select_for_update().exclude(Silindi=True), pk=yuda.pk)
                if action in grid_actions:
                    if not edit:
                        raise PermissionDenied
                    if not constant_time_compare(request.POST.get('grid_version', ''),
                                                 grid_version(yuda.pk, candidates)):
                        raise ValidationError('Kalıp bilgileri veya teklifler değişti. Sayfayı yenileyip tekrar deneyin.')
                    if action == 'draft':
                        new_draft(yuda, request.user)
                    elif action == 'issue':
                        issue(yuda, request.user, request.POST, list(candidates))
                    else:
                        formset = CandidateFormSet(request.POST, queryset=candidates)
                        selected_rows = set(request.POST.getlist('selected_rows'))
                        for form in formset:
                            form.selected_for_offer = form.prefix in selected_rows
                        target = request.POST.get('target', '')
                        if not formset.is_valid():
                            raise ValidationError('Kalıp satırlarındaki hataları düzeltin.')
                        rows = formset.save(commit=False)
                        for candidate in rows:
                            candidate.yuda = yuda
                            candidate.save()
                        if rows:
                            event(yuda, request.user, 'Kalıp adayları kaydedildi',
                                  note=', '.join(row.drawing for row in rows))
                        if action == 'save_offer':
                            selected = [form for form in formset if form.selected_for_offer]
                            if len(selected) != len(selected_rows) or any(form.instance.pk is None for form in selected):
                                raise ValidationError('Teklif için bilgileri doldurulmuş kalıp satırlarını seçin.')
                            if not selected:
                                raise ValidationError('Teklif oluşturmak için en az bir kalıp seçin.')
                            if target and len(selected) != 1:
                                raise ValidationError('Taslak veya revizyonla devam etmek için tek bir kalıp seçin.')
                            for form in selected:
                                candidate = form.instance
                                issue(yuda, request.user, request.POST, [candidate],
                                      row_currencies={str(candidate.pk): form.cleaned_data.get('currency')})
                else:
                    act(yuda, request.user, user_roles, action, request.POST)
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        else:
            messages.success(request, 'İşlem kaydedildi.')
            return redirect('ArslanTakipApp:yuda_offers', yuda_id=yuda.pk)
    return render(request, 'ArslanTakipApp/yudaOffers.html', {
        **offer_page_context(yuda, user_roles, candidates.all(), formset),
        'selected_target': target,
    })


def offer_page_context(yuda, user_roles, candidates, formset=None):
    edit = 'Kalıphane' in user_roles
    if edit and formset is None:
        formset = CandidateFormSet(queryset=candidates)
    offers = offers_by_revision(yuda)
    comments_by_offer = {}
    comments = yuda.offer_events.filter(action=ACTIONS['comment'][1]).select_related('actor').order_by('pk')
    for comment in comments:
        comments_by_offer.setdefault(comment.offer_id, []).append(comment)
    for offer in offers:
        offer.actions = [(key, label) for key, (role, label, states) in ACTIONS.items()
                         if role in user_roles and offer.status in states]
        offer.comments = comments_by_offer.get(offer.pk, [])
        offer.decision_rows = [(row, offer.decisions.get(row['id'], ''))
                               for row in offer.snapshot.get('rows', [])]
    return {
        'yuda': yuda, 'can_edit': edit, 'candidates': candidates, 'formset': formset,
        'catalog': catalog_data() if edit else {}, 'offers': offers, 'stats': summary(list(candidates), offers),
        'offer_targets': [
            offer for offer in offers
            if offer.status == S.DRAFT or (offer.status == S.WAITING and offer.request_kind == 'revision')
        ] if edit else [],
        'grid_version': grid_version(yuda.pk, candidates) if edit else '',
    }


@login_required
@require_GET
def offer_pdf(request, yuda_id, offer_id):
    visible = access(request.user, YudaForm.objects.exclude(Silindi=True)).filter(pk=yuda_id)
    offer = get_object_or_404(YudaOffer, yuda__in=visible, pk=offer_id, pdf__isnull=False)
    return HttpResponse(bytes(offer.pdf), content_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="{offer.reference}.pdf"',
        'Cache-Control': 'private, no-store',
    })
