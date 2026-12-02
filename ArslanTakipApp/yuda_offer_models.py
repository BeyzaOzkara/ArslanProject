from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class DieSize(models.Model):
    press = models.CharField(max_length=80)
    diameter = models.DecimalField(max_digits=8, decimal_places=3)
    length = models.DecimalField(max_digits=8, decimal_places=3)
    active = models.BooleanField(default=True)
    source = models.CharField(max_length=80, blank=True)
    ring = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['press', 'diameter', 'length'], name='yuda_die_size_unique')]

    def __str__(self):
        return f'{self.press} · Ø{self.diameter:g} × {self.length:g}'


class BolsterSize(models.Model):
    die = models.ForeignKey(DieSize, on_delete=models.PROTECT, related_name='bolsters')
    diameter = models.DecimalField(max_digits=8, decimal_places=3)
    length = models.DecimalField(max_digits=8, decimal_places=3)
    ring = models.DecimalField(max_digits=8, decimal_places=3, null=True, blank=True)
    active = models.BooleanField(default=True)
    source = models.CharField(max_length=80, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['die', 'diameter', 'length'], name='yuda_bolster_unique')]

    def __str__(self):
        size = f'Ø{self.diameter:g} × {self.length:g}'
        return f'{size} · Ring {self.ring:g} mm' if self.ring is not None else size


def money():
    return models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                               validators=[MinValueValidator(Decimal('0'))])


class DieCandidate(models.Model):
    class Technical(models.TextChoices):
        PENDING = 'pending', 'Bekliyor'
        APPROVED = 'approved', 'Onay'
        REJECTED = 'rejected', 'Ret'

    class Kind(models.TextChoices):
        SET = 'set', 'Takım'
        CAP = 'cap', 'Kapak'
        BRIDGE = 'bridge', 'Köprü'
        SUPPORT = 'support', 'Destek'
        STAMP = 'stamp', 'Mühre'

    yuda = models.ForeignKey('YudaForm', on_delete=models.PROTECT, related_name='die_candidates')
    drawing = models.CharField(max_length=120)
    technical = models.CharField(max_length=12, choices=Technical.choices, default=Technical.PENDING)
    weight = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True,
                                 validators=[MinValueValidator(Decimal('0.001'))])
    figures = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    die = models.ForeignKey(DieSize, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.SET)
    has_bolster = models.BooleanField(null=True, blank=True)
    bolster = models.ForeignKey(BolsterSize, on_delete=models.PROTECT, null=True, blank=True)
    category = models.CharField(max_length=60, blank=True)
    die_list_price = money()
    bolster_list_price = money()
    die_price = money()
    bolster_price = money()
    description = models.CharField(max_length=600, blank=True)

    @property
    def total(self):
        if self.die_price is None or self.has_bolster is None:
            return None
        if self.has_bolster:
            return self.die_price + self.bolster_price if self.bolster_price is not None else None
        return self.die_price

    @property
    def offerable(self):
        return (self.technical == self.Technical.APPROVED and self.die_id and self.figures
                and self.total is not None and (not self.has_bolster or self.bolster_id))


class DieCatalogPrice(models.Model):
    die = models.ForeignKey(DieSize, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=DieCandidate.Kind.choices)
    category = models.CharField(max_length=60, blank=True)
    price = money()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['die', 'kind', 'category'], name='yuda_die_price_unique')]


class BolsterCatalogPrice(models.Model):
    bolster = models.OneToOneField(BolsterSize, on_delete=models.PROTECT)
    price = money()


class YudaOffer(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Taslak'
        READY = 'ready', 'Teklif hazırlandı'
        SENT = 'sent', 'Müşteriye iletildi'
        WAITING = 'waiting', 'Kalıphaneden cevap bekleniyor'
        REVISED = 'revised', 'Revize teklif hazırlandı'
        PARTIAL = 'partial', 'Kısmen kabul'
        ACCEPTED = 'accepted', 'Kabul'
        REJECTED = 'rejected', 'Ret'
        CANCELLED = 'cancelled', 'İptal'

    yuda = models.ForeignKey('YudaForm', on_delete=models.PROTECT, related_name='offers')
    number = models.PositiveIntegerField()
    revision = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    resume_status = models.CharField(max_length=12, blank=True)
    request_kind = models.CharField(max_length=12, blank=True)
    snapshot = models.JSONField(default=dict, blank=True)
    pdf = models.BinaryField(null=True, editable=False)
    decisions = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['yuda', 'number', 'revision'], name='yuda_offer_revision_unique')]

    @property
    def reference(self):
        return f'YUDA-{self.yuda_id}-T{self.number:03d}-R{self.revision:02d}'

    @property
    def expected_action(self):
        return {
            self.Status.DRAFT: 'Kalıphane · PDF hazırla',
            self.Status.READY: 'Satış · Müşteriye ilet',
            self.Status.REVISED: 'Satış · Müşteriye ilet',
            self.Status.SENT: 'Satış · Müşteri kararlarını kaydet',
            self.Status.WAITING: 'Kalıphane · Talebi yanıtla',
        }.get(self.status, '—')


class YudaOfferEvent(models.Model):
    offer = models.ForeignKey(YudaOffer, on_delete=models.PROTECT, related_name='events', null=True)
    yuda = models.ForeignKey('YudaForm', on_delete=models.PROTECT, related_name='offer_events')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=80)
    note = models.TextField(blank=True)
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
