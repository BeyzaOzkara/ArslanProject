
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from guardian.shortcuts import assign_perm
from openpyxl import Workbook
from openpyxl.comments import Comment as CellComment
from openpyxl.styles import GradientFill, PatternFill

from .management.commands.import_yuda_catalog import PRESSES
from .models import Notification, YudaForm, YudaOnay
from .yuda_offer_models import BolsterSize, DieCandidate, DieCatalogPrice, DieSize, YudaOffer


class CatalogImportTests(TestCase):
    def test_marks_decimals_ring_ambiguity_and_idempotence(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Sayfa1'
        for index, press in enumerate(PRESSES, 8):
            cell = sheet.cell(3, index, f'({press})')
            if index != 13:
                cell.fill = PatternFill('solid', fgColor=f'FF00{index:02X}00')
        sheet['G4'] = 'Ø249,5X160 MM'
        for column, mark in zip('HIJK', ['X', 'M', 'K', 'MT']):
            sheet[f'{column}4'] = mark
        sheet['N4'] = 'Ø300x120,5'
        sheet['N4'].fill = GradientFill(stop=['FFFDE2', 'EEAA77'])
        sheet['N4'].comment = CellComment('2750: 55mm Ring', 'Author')
        sheet['O4'] = 'Ø330x120,5'
        sheet['P4'] = 'Ø457x225'
        sheet['P4'].fill = PatternFill('solid', fgColor='FF000800')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'catalog.xlsx'
            workbook.save(path)
            report = StringIO()
            call_command('import_yuda_catalog', str(path), stderr=report, stdout=StringIO())
            self.assertFalse(DieSize.objects.exists())
            self.assertIn('O4: renk eşleşmesi belirsiz', report.getvalue())
            for _ in range(2):
                call_command('import_yuda_catalog', str(path), '--apply',
                             stderr=StringIO(), stdout=StringIO())
        self.assertEqual(DieSize.objects.count(), 4)
        self.assertEqual(BolsterSize.objects.count(), 2)
        bolster = BolsterSize.objects.get(die__press='2750')
        self.assertEqual(bolster.die.diameter, Decimal('249.5'))
        self.assertEqual(bolster.length, Decimal('120.5'))
        self.assertEqual(bolster.ring, Decimal('55'))


class OfferWorkflowTests(TestCase):
    def setUp(self):
        self.yuda = YudaForm.objects.create(YudaNo='Y-42', MusteriFirmaAdi='Örnek Çelik')
        self.other = YudaForm.objects.create(YudaNo='Y-43')
        self.engineer = User.objects.create_user('engineer')
        self.sales = User.objects.create_user('sales')
        self.viewer = User.objects.create_user('viewer')
        self.outsider = User.objects.create_user('outsider')
        self.die_group = Group.objects.create(name='Kaliphane Bolumu')
        self.engineer.groups.add(self.die_group)
        self.sales.groups.add(Group.objects.create(name='Yurt Ici Satis Bolumu'))
        for user in (self.engineer, self.sales, self.viewer):
            assign_perm('gorme_yuda', user, self.yuda)
        self.vote = YudaOnay.objects.create(Yuda=self.yuda, Group=self.die_group, OnayDurumu=True)
        self.die = DieSize.objects.create(press='2750', diameter=300, length=193)
        self.other_die = DieSize.objects.create(press='4000', diameter=300, length=193)
        self.bolster = BolsterSize.objects.create(die=self.other_die, diameter=420, length=150)
        self.url = reverse('ArslanTakipApp:yuda_offers', kwargs={'yuda_id': self.yuda.pk})

    def post(self, user, **data):
        self.client.force_login(user)
        if data['action'] in {'save', 'issue', 'draft', 'save_offer'} and 'grid_version' not in data:
            data['grid_version'] = self.client.get(self.url).context['grid_version']
        return self.client.post(self.url, data)

    def candidate(self, drawing):
        return self.yuda.die_candidates.create(drawing=drawing, die=self.die, has_bolster=False,
                                               figures=2, technical='approved', die_price='120.00')

    def form_data(self, **fields):
        return {'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 0,
                **{f'form-0-{key}': value for key, value in fields.items()}}

    def test_partial_save_and_server_catalog_validation(self):
        fields = self.form_data(drawing='R-1', technical='pending', kind='set')
        self.assertEqual(self.post(self.engineer, action='save', **fields).status_code, 302)
        partial = self.yuda.die_candidates.get()
        self.assertIsNone(partial.has_bolster)
        self.assertIsNone(partial.die_id)
        bad = self.form_data(id=partial.pk, drawing='R-1', technical='approved', kind='set',
                             die=self.die.pk, has_bolster='true', bolster=self.bolster.pk)
        bad['form-INITIAL_FORMS'] = 1
        response = self.post(self.engineer, action='save', **bad)
        self.assertContains(response, 'kalıp ölçüsüyle uyumlu değil')
        partial.refresh_from_db()
        self.assertEqual(partial.technical, 'pending')

    def test_permission_scoping_and_stale_grid(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.post(self.sales, action='draft').status_code, 403)
        self.client.force_login(self.engineer)
        token = self.client.get(self.url).context['grid_version']
        self.candidate('R-1')
        response = self.post(self.engineer, action='save', grid_version=token)
        self.assertContains(response, 'Kalıp bilgileri veya teklifler değişti')
        other = DieCandidate.objects.create(yuda=self.other, drawing='Öteki')
        response = self.post(self.engineer, action='issue', selected=[other.pk], currency='EUR')
        self.assertContains(response, 'bu YUDA’ya ait değil')
        self.assertFalse(YudaOffer.objects.exists())

    def test_repeated_issue_does_not_create_a_duplicate(self):
        candidate = self.candidate('R-1')
        self.client.force_login(self.engineer)
        token = self.client.get(self.url).context['grid_version']
        data = {'action': 'issue', 'selected': [candidate.pk], 'currency': 'EUR', 'grid_version': token}
        self.assertEqual(self.post(self.engineer, **data).status_code, 302)
        self.assertContains(self.post(self.engineer, **data), 'teklifler değişti')
        self.assertEqual(self.yuda.offers.count(), 1)

    def test_price_matching_and_manual_override(self):
        DieCatalogPrice.objects.create(die=self.die, kind='set', category='A', price='100.00')
        data = self.form_data(drawing='R-1', technical='approved', kind='set', figures=3,
                              die=self.die.pk, category='A', has_bolster='false', die_price='85.50')
        self.assertEqual(self.post(self.engineer, action='save', **data).status_code, 302)
        row = self.yuda.die_candidates.get()
        self.assertEqual(row.die_list_price, Decimal('100.00'))
        self.assertEqual(row.total, Decimal('85.50'))

    def test_save_offer_creates_separate_offer_and_pdf_for_each_candidate(self):
        fields = self.form_data(drawing='R-NEW', technical='approved', kind='set', figures=3,
                                die=self.die.pk, has_bolster='false', die_price='85.50', currency='USD')
        fields.update({key.replace('form-0-', 'form-1-'): value
                       for key, value in fields.items() if key.startswith('form-0-')})
        fields.update({'form-TOTAL_FORMS': 2, 'form-1-drawing': 'R-EUR', 'form-1-currency': 'EUR',
                       'form-1-die_price': '100'})
        response = self.post(self.engineer, action='save_offer', selected_rows=['form-0', 'form-1'], **fields)
        self.assertEqual(response.status_code, 302)
        candidate = self.yuda.die_candidates.get(drawing='R-NEW')
        first, second = self.yuda.offers.order_by('number')
        self.assertEqual([row['id'] for row in first.snapshot['rows']], [str(candidate.pk)])
        self.assertEqual([row['drawing'] for row in second.snapshot['rows']], ['R-EUR'])
        self.assertNotEqual(first.reference, second.reference)
        self.assertEqual(first.snapshot['totals'], {'USD': '85.50'})
        self.assertEqual(second.snapshot['totals'], {'EUR': '100.00'})
        self.assertTrue(bytes(first.pdf).startswith(b'%PDF'))
        self.assertTrue(bytes(second.pdf).startswith(b'%PDF'))
        page = self.client.get(self.url)
        self.assertContains(page, '85.50 USD')
        self.assertContains(page, '100.00 EUR')

    def test_save_offer_validation_rolls_back_candidate_edits(self):
        candidate = self.candidate('R-OLD')
        fields = self.form_data(id=candidate.pk, drawing='R-EDIT', technical='pending', kind='set',
                                die=self.die.pk, has_bolster='false', die_price='85.50', currency='EUR')
        fields['form-INITIAL_FORMS'] = 1
        response = self.post(self.engineer, action='save_offer', selected_rows=['form-0'],
                             **fields)
        self.assertContains(response, 'Seçili kalıplarda teknik onay')
        self.assertContains(response, 'value="form-0" aria-label="Teklif için seç" checked')
        self.assertContains(response, '<option value="EUR" selected>EUR</option>')
        candidate.refresh_from_db()
        self.assertEqual(candidate.drawing, 'R-OLD')
        self.assertFalse(self.yuda.offers.exists())

    def test_workflow_revision_pdf_decisions_and_vote_independence(self):
        first, second = self.candidate('R-1'), self.candidate('R-2')
        with patch('ArslanTakipApp.yuda_offers.publish_notification') as publish, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(self.engineer, action='issue', selected=[first.pk, second.pk],
                                       currency='EUR').status_code, 302)
        offer = self.yuda.offers.get()
        initial_pdf = bytes(offer.pdf)
        self.assertTrue(initial_pdf.startswith(b'%PDF'))
        self.assertEqual(publish.call_count, 2)
        self.assertTrue(Notification.objects.filter(user=self.sales, subject='YUDA Teklif').exists())
        self.assertEqual(self.post(self.engineer, action='send', offer=offer.pk).status_code, 403)
        self.assertEqual(self.post(self.sales, action='question', offer=offer.pk, note='Ölçü?').status_code, 302)
        self.assertEqual(self.post(self.engineer, action='answer', offer=offer.pk, note='Doğrulandı').status_code, 302)
        self.assertEqual(self.post(self.sales, action='send', offer=offer.pk).status_code, 302)
        self.post(self.sales, action='decision', offer=offer.pk, **{f'decision_{first.pk}': 'accept'})
        offer.refresh_from_db()
        self.assertEqual(offer.status, 'partial')
        self.post(self.viewer, action='comment', offer=offer.pk, note='Yorum')
        self.assertContains(self.client.get(self.url), 'Yorum')
        self.post(self.sales, action='revision', offer=offer.pk, note='Yeni fiyat')
        self.yuda.die_candidates.filter(pk=first.pk).update(die_price='98.00')
        self.assertEqual(self.post(self.engineer, action='issue', selected=[first.pk], target=offer.pk,
                                   currency='EUR').status_code, 302)
        offer.refresh_from_db()
        revised = self.yuda.offers.get(revision=1)
        self.assertEqual(revised.snapshot['total'], '98.00')
        self.assertEqual(revised.status, 'revised')
        self.assertEqual(offer.snapshot['total'], '240.00')
        self.assertEqual(bytes(offer.pdf), initial_pdf)
        url = reverse('ArslanTakipApp:yuda_offer_pdf', kwargs={'yuda_id': self.yuda.pk, 'offer_id': offer.pk})
        self.assertEqual(self.client.get(url).content, initial_pdf)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.vote.refresh_from_db()
        self.assertTrue(self.vote.OnayDurumu)
