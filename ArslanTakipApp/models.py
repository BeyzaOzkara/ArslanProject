import datetime
from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.auth.models import User
from django.contrib.postgres.fields import ArrayField
from django.db.models import Index, Q
from django.contrib.auth.models import Group
from .mail_report_settings import parse_email_addresses


class MailReportSettings(models.Model):
    code = models.CharField('Rapor kodu', max_length=50, unique=True,
                            choices=[('sevkiyat', 'Sevkiyat Raporu'),
                                     ('daily_test', 'Güncel Test Raporu'),
                                     ('profiles_without_orders', 'Profil Sipariş Takip Raporu'),
                                     ('die_transfer', 'Kalıp Transferi'),
                                     ('die_test', 'Test Alınması Gereken Kalıp')])
    name = models.CharField('Rapor adı', max_length=150)
    is_active = models.BooleanField('Gönderim aktif', default=True, help_text=(
        'Pasifken rapor gönderilmez. Yeniden etkinleştirmek geçmiş bildirimleri veya kaçırılan saatleri tekrar göndermez.'
    ))
    to_addresses = models.TextField('Alıcılar (TO)', blank=True,
                                    help_text='Her satıra bir e-posta adresi yazın. Virgül ve noktalı virgül de kullanılabilir.')
    cc_addresses = models.TextField('Bilgi (CC)', blank=True,
                                    help_text='Her satıra bir e-posta adresi yazın. Boş bırakılabilir.')
    sender_addresses = models.TextField('İzin verilen göndericiler', blank=True,
                                        help_text='Raporu tetikleyebilecek adresler. Konu ve içerik koşulları da aranır.')
    test_sender_addresses = models.TextField('Deneme göndericileri', blank=True, help_text=(
        'İzin verilen göndericilerden seçin. Bu adreslerden gelen bildirimlerde TO ve CC '
        'yalnızca bildirimi gönderen adres olur; normal dağıtım listesine gönderilmez.'
    ))
    updated_at = models.DateTimeField('Son güncelleme', auto_now=True)
    include_actor = models.BooleanField('İşlemi yapan kullanıcıya da gönder', default=False)
    include_representative = models.BooleanField('İlgili müşteri temsilcisine de gönder', default=False)

    class Meta:
        verbose_name = 'Mail raporu ayarı'
        verbose_name_plural = 'Mail raporu ayarları'
        ordering = ['name']

    def __str__(self):
        return self.name

    def addresses(self, field):
        return parse_email_addresses(getattr(self, field))

    def clean(self):
        super().clean()
        parsed = {}
        errors = {}
        for field in ('to_addresses', 'cc_addresses', 'sender_addresses', 'test_sender_addresses'):
            try:
                parsed[field] = self.addresses(field)
                setattr(self, field, '\n'.join(parsed[field]))
            except ValidationError as exc:
                errors[field] = exc.messages
        if self.is_active:
            if self.code == 'sevkiyat':
                required_fields = ('to_addresses', 'sender_addresses')
            elif self.code in ('die_transfer', 'die_test'):
                required_fields = ()  # Ortak liste boş olabilir; pres satırlarında alıcı tanımlanır.
            else:
                required_fields = ('to_addresses',)
            for field in required_fields:
                if field in parsed and not parsed[field]:
                    errors[field] = 'Gönderim aktifken en az bir adres girilmelidir.'
        if 'sender_addresses' in parsed and 'test_sender_addresses' in parsed:
            if not set(parsed['test_sender_addresses']).issubset(parsed['sender_addresses']):
                errors['test_sender_addresses'] = 'Deneme göndericilerini izin verilen göndericilere de ekleyin.'
        if self.code != 'sevkiyat':
            for field in ('sender_addresses', 'test_sender_addresses'):
                if parsed.get(field):
                    errors[field] = 'Bu raporda mail adresiyle tetikleyen gönderici tanımlanmaz.'
        if errors:
            raise ValidationError(errors)


class MailReportRoute(models.Model):
    report = models.ForeignKey(MailReportSettings, on_delete=models.CASCADE, related_name='routes',
                               verbose_name='Mail raporu')
    route_key = models.CharField('Pres / hedef kodu', max_length=100,
                                 help_text='Lokasyondaki pres koduyla aynı olmalı. Örnek: 1100-1, Yeni 1100.')
    is_active = models.BooleanField('Bu hedefe gönderim aktif', default=True)
    to_addresses = models.TextField('Ek alıcılar (TO)', blank=True)
    cc_addresses = models.TextField('Ek bilgi (CC)', blank=True)
    updated_at = models.DateTimeField('Son güncelleme', auto_now=True)

    class Meta:
        verbose_name = 'Mail raporu pres dağıtımı'
        verbose_name_plural = 'Mail raporu pres dağıtımları'
        ordering = ['route_key']
        constraints = [models.UniqueConstraint(fields=['report', 'route_key'], name='unique_mail_report_route')]

    def __str__(self):
        return f'{self.report} / {self.route_key}'

    def addresses(self, field):
        return parse_email_addresses(getattr(self, field))

    def clean(self):
        super().clean()
        self.route_key = self.route_key.strip()
        errors = {}
        if not self.route_key:
            errors['route_key'] = 'Pres / hedef kodu boş bırakılamaz.'
        if self.report_id and self.report.code not in ('die_transfer', 'die_test'):
            errors['report'] = 'Pres dağıtımı yalnızca hareket sonrası mail raporları için kullanılır.'
        for field in ('to_addresses', 'cc_addresses'):
            try:
                setattr(self, field, '\n'.join(self.addresses(field)))
            except ValidationError as exc:
                errors[field] = exc.messages
        if errors:
            raise ValidationError(errors)

# Create your models here.
class Location(models.Model):
    locationName = models.CharField(max_length=255, verbose_name="Lokasyon İsmi")
    presKodu = models.CharField(max_length=250, null=True, blank=True)
    locationRelationID = models.ForeignKey("self", on_delete=models.CASCADE, blank =True, null=True)
    isPhysical = models.BooleanField(verbose_name="Fiziksel Bir Konum mu?")
    capacity = models.IntegerField(null=True, blank=True)
    # NULL → Kalıp Arşivi lokasyonu | 'transfer' → yalnızca Transfer Takip | 'universal' → her iki modül
    module_tag = models.CharField(max_length=50, null=True, blank=True, verbose_name="Modül Etiketi")
    
    def __str__(self):
        return self.locationName
    
    class Meta:
        permissions = [("dg_view_location", "Gorme Yetkisi Var"), 
                       ("gonder_view_location", "Gonderme Yetkisi Var"), 
                       ("meydan_view_location", "Meydan Gorme Yetkisi Var"), 
                       ("goz_view_location", "Goz Gorme Yetkisi Var"),
                        ("kalipEkran_view_location", "Kalip Ekrani Gorme Yetkisi Var")]

#veritabanı isimlerini ingilizce yap
#blank true eklenecekleri belirle
class DiesLocation(models.Model): #Kalıpların son konumları
    kalipNo = models.CharField(primary_key=True, verbose_name="Kalıp Numarası")
    kalipVaris = models.ForeignKey(Location, on_delete=models.CASCADE, null=True)
    hareketTarihi = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        managed = False
        db_table = 'View1_KalipLastLocation'

class LocationDies(models.Model): #konumların içindeki kalıplar
    location_id = models.IntegerField(null=True)
    locationName = models.CharField(null=True)
    kalip_list = models.TextField(null=True)

    class Meta:
        managed=False
        db_table = 'View_DiesInLocations'

#bir yerden diğer yere aktarılması, tarih saat, kim
class Hareket(models.Model):
    kalipNo = models.CharField(null=False, verbose_name="Kalıp Numarası")
    kalipKonum = models.ForeignKey(Location, on_delete=models.CASCADE, blank=True, null =True, related_name="kalip_konum", verbose_name="Kalıp Konum")
    kalipVaris = models.ForeignKey(Location, on_delete=models.CASCADE, null =True, related_name="kalip_varis", verbose_name="Kalıp Varış")
    hareketTarihi = models.DateTimeField(auto_now=True, null=True)
    kimTarafindan = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="Kim Tarafından")
    aciklama = models.CharField(null=True, blank=True)

    class Meta:
        verbose_name="Hareket"
        verbose_name_plural="Hareketler"

#Hareket object ne gözüksün??    
    def __str__(self):
        return str(self.kalipNo)

class Firma(models.Model):
    FirmaKodu = models.CharField(primary_key=True)
    FirmaAdi = models.CharField(null=True, blank=True)
    FirmaKisaAdi = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'Firma'


class UrunCikisi(models.Model):
    # Sevkiyat toplamı için gereken mevcut SQL Server kolonları.
    Kimlik = models.IntegerField(primary_key=True)
    Tarih = models.DateTimeField(null=True, blank=True)
    FirmaKodu = models.CharField(null=True, blank=True)
    ToplamKg = models.FloatField(null=True, blank=True)
    FirmaAdi = models.CharField(null=True, blank=True)
    SatisPozisyon = models.CharField(null=True, blank=True)
    SevkEdildi = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'UrunCikisi'


class SevkiyatRaporu(models.Model):
    # View satırları aynı Kimlik'i tekrarlayabilir; yalnızca okuma için kullanılır.
    Kimlik = models.IntegerField(primary_key=True)
    KartTuru = models.CharField(null=True, blank=True)
 
    class Meta:
        managed = False
        db_table = 'View060_SevkiyatRaporu'

class SevkiyatPlanlama(models.Model):
    Kimlik = models.BigIntegerField(primary_key=True)
    KartNo = models.BigIntegerField(null=True)

    FirmaKodu = models.TextField(null=True, blank=True)
    FirmaAdi = models.TextField(null=True, blank=True)
    SiparisNo = models.TextField(null=True, blank=True)
    MSiparisNo = models.TextField(null=True, blank=True)
    ProfilNo = models.TextField(null=True, blank=True)
    YuzeyOzelligi = models.TextField(null=True, blank=True)

    Siparismm = models.FloatField(null=True)
    KartTuru = models.TextField(null=True, blank=True)
    KartAktif = models.IntegerField(null=True)
    SiparisDurum = models.TextField(null=True, blank=True)
    SiparisTamam = models.TextField(null=True, blank=True)
    SonTermin = models.DateTimeField(null=True)
    MiktarKontrolBirim = models.TextField(null=True, blank=True)

    BulunduguYer = models.TextField(null=True, blank=True)
    Rota = models.TextField(null=True, blank=True)
    RotaSonu = models.TextField(null=True, blank=True)
    RotaSira = models.IntegerField(null=True)

    PlanlananMm = models.FloatField(null=True)
    Mm = models.FloatField(null=True)
    IslemTuru = models.TextField(null=True, blank=True)
    GirenAdet = models.FloatField(null=True)
    TashihAdet = models.FloatField(null=True)
    TashihKg = models.FloatField(null=True)
    Adet = models.FloatField(null=True)
    Kg = models.FloatField(null=True)
    StokAdet = models.FloatField(null=True)
    StokKg = models.FloatField(null=True)

    SatirTuru = models.TextField(null=True, blank=True)
    FisKimlik = models.BigIntegerField(null=True)
    FisKalemKimlik = models.BigIntegerField(null=True)
    FisTarihi = models.DateTimeField(null=True)
    GercekSevkTarihi = models.DateTimeField(null=True)
    SevkEdildi = models.TextField(null=True, blank=True)
    FisAdet = models.FloatField(null=True)
    FisKg = models.FloatField(null=True)
    KasaNo = models.TextField(null=True, blank=True)
    SevkFirmaKodu = models.TextField(null=True, blank=True)
    SevkFirmaAdi = models.TextField(null=True, blank=True)

    ErpStokSatiri = models.BooleanField(null=True)
    SonIstasyonMu = models.BooleanField(null=True)
    TestereSonrasiMi = models.BooleanField(null=True)
    BlokeMi = models.BooleanField(null=True)
    IlaveIslemMi = models.BooleanField(null=True)
    PozisyonSira = models.IntegerField(null=True)

    SiparisAdet = models.FloatField(null=True)
    SiparisKg = models.FloatField(null=True)
    ToleransArti = models.FloatField(null=True)
    ToleransEksi = models.FloatField(null=True)

    SevkAdet = models.FloatField(null=True)
    SevkKg = models.FloatField(null=True)
    SonSevkTarihi = models.DateTimeField(null=True)
    SevkKaynagi = models.TextField(null=True, blank=True)

    KalanAdet = models.FloatField(null=True)
    KalanKg = models.FloatField(null=True)
    ErpKalanAdet = models.FloatField(null=True)
    ErpKalanKg = models.FloatField(null=True)

    MevcutAdet = models.FloatField(null=True)
    MevcutKg = models.FloatField(null=True)
    IlaveStokAdet = models.FloatField(null=True)
    IlaveStokKg = models.FloatField(null=True)
    SevkeHazirAdet = models.FloatField(null=True)
    SevkeHazirKg = models.FloatField(null=True)
    TamAdet = models.FloatField(null=True)
    TamKg = models.FloatField(null=True)
    TamSevkeHazirAdet = models.FloatField(null=True)
    TamSevkeHazirKg = models.FloatField(null=True)

    SevkiyattanTashihIslemSayisi = models.BigIntegerField(null=True)
    SevkiyattanTashihAdet = models.FloatField(null=True)
    SevkiyattanTashihKg = models.FloatField(null=True)
    SevkiyatPozisyonTransferAdet = models.FloatField(null=True)
    SevkiyatPozisyonTransferKg = models.FloatField(null=True)

    ToleransBazKg = models.FloatField(null=True)
    TamToleransAltAdet = models.FloatField(null=True)
    TamToleransUstAdet = models.FloatField(null=True)
    TamToleransAltKg = models.FloatField(null=True)
    TamToleransUstKg = models.FloatField(null=True)

    TamToleransDisiAdet = models.BooleanField(null=True)
    TamToleransDisiKg = models.BooleanField(null=True)
    TamToleransDisi = models.BooleanField(null=True)
    MiktarToleransUyarisi = models.TextField(null=True, blank=True)

    ManuelPlanUygun = models.BooleanField(null=True)
    OtomatikPlanUygun = models.BooleanField(null=True)
    OtomatikOncelik = models.IntegerField(null=True)

    class Meta:
        managed = False
        db_table = "View_SevkiyatPlanlama"
        verbose_name = "Sevkiyat Planlama"
        verbose_name_plural = "Sevkiyat Planlama"

    def __str__(self):
        return f"{self.KartNo} - {self.ProfilNo} - {self.SatirTuru}"

class SevkiyatPlanlamaAktif(models.Model):
    KartNo = models.BigIntegerField(primary_key=True)

    FirmaKodu = models.TextField(null=True, blank=True)
    FirmaAdi = models.TextField(null=True, blank=True)
    SiparisNo = models.TextField(null=True, blank=True)
    MSiparisNo = models.TextField(null=True, blank=True)
    ProfilNo = models.TextField(null=True, blank=True)
    YuzeyOzelligi = models.TextField(null=True, blank=True)
    Siparismm = models.FloatField(null=True)
    KartTuru = models.TextField(null=True, blank=True)

    SiparisDurum = models.TextField(null=True, blank=True)
    MiktarKontrolBirim = models.TextField(null=True, blank=True)
    SonTermin = models.DateTimeField(null=True)
    TermineGoreSira = models.DateField()

    SiparisAdet = models.FloatField(null=True)
    SiparisKg = models.FloatField(null=True)
    SevkAdet = models.FloatField(null=True)
    SevkKg = models.FloatField(null=True)
    KalanAdet = models.FloatField(null=True)
    KalanKg = models.FloatField(null=True)

    MevcutAdet = models.FloatField(null=True)
    MevcutKg = models.FloatField(null=True)
    TamAdet = models.FloatField(null=True)
    TamKg = models.FloatField(null=True)
    SevkeHazirAdet = models.FloatField(null=True)
    SevkeHazirKg = models.FloatField(null=True)

    SevkeHazirMi = models.BooleanField()
    BlokeMi = models.BooleanField()

    ToleransArti = models.FloatField(null=True)
    ToleransEksi = models.FloatField(null=True)
    ToleransBazKg = models.FloatField(null=True)
    TamToleransDisiAdet = models.BooleanField(null=True)
    TamToleransDisiKg = models.BooleanField(null=True)

    ManuelPlanUygun = models.BooleanField()
    OtomatikPlanUygun = models.BooleanField()
    OtomatikOncelik = models.IntegerField()

    class Meta:
        managed = False
        db_table = "View_SevkiyatPlanlamaAktif"
        verbose_name = "Aktif Sevkiyat Planlama"
        verbose_name_plural = "Aktif Sevkiyat Planlama"

    def __str__(self):
        return f"{self.KartNo} - {self.ProfilNo} - {self.FirmaAdi}"

class SevkiyatFaturaListesi(models.Model):
    # View aynı Kimlik için birden fazla satır döndürebilir. Kimlik burada
    # ORM eşlemesi içindir; bu model üzerinden kayıt güncellenmemelidir.
    Kimlik = models.IntegerField(primary_key=True)
    Tarih = models.DateTimeField(null=True, blank=True)
    FirmaAdi = models.CharField(null=True, blank=True)
    KartTuru = models.CharField(null=True, blank=True)
    SevkEdildi = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View030_SevkiyatFaturaListesi'

class KalipTeniferOmur(models.Model):
    KalipNo = models.CharField(max_length=50, null=True)
    Cinsi = models.CharField(max_length=50, null=True)
    Miktar = models.FloatField(null=True)
    IlkAgirlik = models.FloatField(null=True)
    SonAgirlik = models.FloatField(null=True)
    TeniferNo = models.IntegerField(null=True)
    OmurMt = models.FloatField(null=True)
    GozAdedi = models.IntegerField(null=True)
    OmurKg = models.FloatField(null=True)

    class Meta:
        managed = False
        db_table = "View019_01KalipTeniferOmur"


class MusteriFirma(models.Model):
    FirmaKodu = models.CharField(blank=True, primary_key=True)
    FirmaAdi = models.CharField(null=True, blank=True)
    MusteriTemsilcisi = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View009_FirmaListesi'

class KalipMs(models.Model):
    KalipNo = models.CharField(primary_key=True)
    ProfilNo = models.CharField(null=True)
    Kimlik = models.IntegerField(null=True)#profilno ile aynısı
    FirmaKodu = models.CharField(null=True)
    FirmaAdi = models.CharField(null=True)
    Cinsi = models.CharField(null=True)
    Miktar = models.FloatField(null=True)
    Capi = models.FloatField(null=True)
    UretimTarihi = models.DateTimeField(null=True)
    GozAdedi = models.IntegerField(null=True)
    Silindi = models.IntegerField(null=True)
    SilinmeSebebi = models.CharField(null=True)
    Bolster = models.CharField(null=True)
    KalipCevresi = models.FloatField(null=True)
    KaliteOkey = models.IntegerField(null=True)
    UreticiFirma = models.CharField(null=True) 
    TeniferOmruMt = models.FloatField(null=True)
    TeniferOmruKg = models.FloatField(null=True)
    TeniferKalanOmurKg = models.FloatField(null=True)
    TeniferNo = models.IntegerField(null=True)
    SonTeniferTarih = models.DateTimeField(null=True)
    SonTeniferKg = models.FloatField(null=True)
    SonTeniferSebebi = models.CharField(null=True)
    SonUretimTarih = models.DateTimeField(null=True)
    SonUretimGr = models.FloatField(null=True)
    UretimTenSonrasiKg = models.FloatField(null=True)
    UretimToplamKg = models.FloatField(null=True)
    ProfilGramaj = models.FloatField(null=True)
    KalipAciklama = models.CharField(null=True)
    SikayetVar = models.IntegerField(null=True)
    KaliteAciklama = models.CharField(null=True)
    AktifPasif = models.CharField(null=True)
    Hatali = models.IntegerField(null=True)
    PresKodu = models.CharField(null=True)
    ResimDizini = models.CharField(null=True)
    PaketBoyu = models.CharField(null=True)
    BariyerOkey = models.IntegerField(null=True, blank=True)
    Create_Time = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = 'View020_KalipListe'

class ProfilMs(models.Model):
    Kimlik = models.IntegerField(null=True, blank=True)
    ProfilNo = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View028_ProfilListe'

class Sepet(models.Model):
    sepet_no = models.CharField(null=True, blank=True)
    baslangic_saati = models.DateTimeField(null=True, blank=True)
    bitis_saati = models.DateTimeField(null=True, blank=True)
    pres_kodu = models.CharField(null=True, blank=True)
    yuklenen = models.JSONField(null=True, blank=True)
    meta_data = models.JSONField(null=True, blank=True)

    class Meta:
        permissions = [("view_4500_uretim", "Uretim Gorme Yetkisi Var")]

class KartDagilim(models.Model):
    profil_no = models.CharField(null=True, blank=True)
    profil_gr = models.FloatField(null=True, blank=True)
    secilen_ext = models.JSONField(null=True, blank=True)
    secilen_sepet = models.JSONField(null=True, blank=True)
    secilen_siparis = models.JSONField(null=True, blank=True)
    dagitilan_kartlar = models.JSONField(null=True, blank=True)
    tarih = models.DateTimeField(auto_now=True, blank=True, null=True)

class KalipMuadil(models.Model):
    profiller = ArrayField(models.CharField(max_length=50),  # Each die ID will be a string (e.g., 'A', 'B', 'C')
        size=None, blank=True,
    )

class QRCode(models.Model):
    qr = models.CharField(null=True, blank=True)
    name = models.CharField(null=True, blank=True)
    detail = models.CharField(null=True, blank=True)

class PresUretimRaporu(models.Model):
    KalipNo = models.CharField(primary_key=True)
    KartNo = models.IntegerField(null=True)
    PresTestereNo = models.IntegerField(null=True)
    Tarih = models.DateTimeField(null=True)
    Operator = models.CharField(null=True)
    StokKodu = models.CharField(null=True)
    StokCinsi = models.CharField(null=True)
    PartiNo = models.CharField(null=True)
    PresKodu = models.CharField(null=True)
    PresAdi = models.CharField(null=True)
    Gerceklesen = models.FloatField(null=True)
    BaslamaSaati = models.DateTimeField(null=True)
    BitisSaati = models.DateTimeField(null=True)
    HataKodu = models.IntegerField(null=True, blank=True)
    HataTuru = models.CharField(null=True, blank=True)
    HataAciklama = models.CharField(null=True)
    Durum = models.CharField(null=True)
    IslemGoren_Kg = models.FloatField(null=True)
    ToplamBilletKg = models.FloatField(null=True)
    Sure = models.DecimalField(null=True, max_digits=18, decimal_places=2)
    
    class Meta:
        managed = False
        db_table = 'View062_PresUretimRaporu'

#siparistamam bloke
class SiparisList(models.Model):
    SiparisNo = models.CharField(null=True, blank=True)
    MSiparisNo = models.CharField(null=True, blank=True)
    Rota = models.CharField(null=True, blank=True)
    Kimlik = models.IntegerField(primary_key=True)
    KartNo = models.IntegerField(null=True)
    KartTuru = models.CharField(null=True)
    ProfilNo = models.CharField(null=True)
    BulunduguYer = models.CharField(null=True)
    KartAktif = models.IntegerField(null=True)
    SiparisTamam = models.CharField(null=True)
    SiparisDurum = models.CharField(null=True)
    SiparisAdet = models.FloatField(null=True)
    GirenKg = models.FloatField(null=True, verbose_name="Sipariş Kg")
    GirenAdet = models.FloatField(null=True)
    Kg = models.FloatField(null=True, verbose_name="Kalan Kg")
    Adet = models.FloatField(null=True)
    PlanlananMm = models.FloatField(null=True)
    Siparismm = models.FloatField(null=True)
    SonTermin = models.DateTimeField(null=True)
    FirmaAdi = models.CharField(null=True)
    KondusyonTuru = models.CharField(null=True)
    Kondusyon = models.CharField(null=True)
    BilletTuru = models.CharField(null=True)
    PresKodu = models.CharField(null=True)
    Profil_Gramaj = models.FloatField(null=True)
    YuzeyOzelligi = models.CharField(null=True)
    RenkOzelligi = models.CharField(null=True)
    RenkKodu = models.CharField(null=True)
    AnaUrun = models.IntegerField(null=True)
    AnaUrunKartNo = models.IntegerField(null=True)
    AnaUrunProfilNo = models.CharField(max_length=20, null=True)
    Bariyer = models.CharField(max_length=5, null=True)
    Montaj = models.CharField(max_length=5, null=True)

    @property
    def SiparisKg(self):
        if self.SiparisAdet is None or self.Siparismm is None or self.Profil_Gramaj is None:
            return None
        return self.SiparisAdet * self.Siparismm * self.Profil_Gramaj / 1000

    class Meta:
        managed = False
        db_table = 'View051_ProsesDepoListesi'

class TestereDepo(models.Model):
    KartNo = models.IntegerField(null=True, blank=True)
    ProfilNo = models.CharField(null=True, blank=True)
    BulunduguYer = models.CharField(null=True, blank=True)
    KartAktif = models.IntegerField(null=True)
    Aktif = models.IntegerField(null=True, blank=True)
    Mm = models.FloatField(null=True, blank=True)
    Adet = models.FloatField(null=True, blank=True)
    Kg = models.FloatField(null=True, blank=True)
    FirmaAdi = models.CharField(null=True)
    KondusyonTuru = models.CharField(null=True)
    Profil_Gramaj = models.FloatField(null=True)
    BilletTuru = models.CharField(null=True, blank=True)
    YuzeyOzelligi = models.CharField(null=True, blank=True)
    PresKodu = models.CharField(null=True, blank=True)
    SonTermin = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View051_TestereDepoListesi'

class PlcData(models.Model): # kullanılmıyor
    plc = models.CharField(blank=True, null=True)
    start = models.DateTimeField(null=True, blank=True)
    stop = models.DateTimeField(null=True, blank=True)
    event = models.CharField(blank=True, null=True)
    singular_params = models.JSONField(null=True, blank=True)
    timed_params = models.JSONField(null=True, blank=True)
    position = models.CharField(null=True, blank=True)
    count = models.BigIntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'plcdata'

class PresUretimTakip(models.Model):
    siparis_kimlik = models.IntegerField(null=True, blank=True)
    kalip_no = models.CharField(null=True, blank=True)
    pres_kodu = models.CharField(null=True, blank=True)
    baslangic_datetime = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "PresUretimTakip"
        verbose_name_plural = "PresUretimTakipler"

class BilletDepoTransfer(models.Model):
    Create_Time = models.DateTimeField(null=True, blank=True)
    Kimlik = models.IntegerField(null=True, blank=True)
    GirenPartiNo = models.CharField(null=True, blank=True)
    GirenBoy = models.FloatField(null=True, blank=True)
    GirenAdet = models.FloatField(null=True, blank=True)
    GirenKg = models.FloatField(null=True, blank=True)
    GirenDepoKodu = models.CharField(null=True, blank=True)
    StokCinsi = models.CharField(null=True, blank=True)
    Aciklama = models.CharField(null=True, blank=True)
    
    class Meta:
        managed = False
        db_table = 'BilletDepoTransfer'

class HammaddePartiListesi(models.Model):
    Billet = models.CharField(null=True, blank=True)
    DepoKodu = models.CharField(null=True, blank=True)
    StokKodu = models.CharField(null=True, blank=True)
    StokCinsi = models.CharField(null=True, blank=True)
    PartiNo = models.CharField(null=True, blank=True)
    TransferCikanKg = models.FloatField(null=True, blank=True)
    UretimKg = models.FloatField(null=True, blank=True)
    KalanKg = models.FloatField(null=True, blank=True)
    Cap = models.FloatField(null=True, blank=True)
    Aciklama = models.CharField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View044_HammaddePartiListesi'

class HammaddeBilletStok(models.Model):
    parti_no = models.CharField(null=True, blank=True)
    kayit_tarihi = models.DateTimeField(auto_now=True)
    konum = models.ForeignKey(Location, on_delete=models.DO_NOTHING, null=True)
    boy = models.FloatField(null=True, blank=True)
    adet = models.IntegerField(null=True, blank=True)
    kg = models.FloatField(null=True, blank=True)
    stok_cinsi = models.CharField(null=True, blank=True)
    aciklama = models.CharField(null=True, blank=True)
    gelen_kimlik = models.IntegerField(null=True)

class HammaddeBilletCubuk(models.Model): #fırın için
    billet_no = models.CharField(null=True, blank=True)
    parti_no =models.CharField(null=True, blank=True)
    stok = models.ForeignKey(HammaddeBilletStok, on_delete=models.DO_NOTHING, null=True)
    guncel_boy = models.FloatField(null=True, blank=True)
    sira = models.IntegerField(null=True, blank=True)
    tarih = models.DateTimeField(null=True, blank=True)

class EkSiparis(models.Model):
    EkNo = models.IntegerField(null=True)
    KartNo = models.IntegerField(null=True)
    Kimlik = models.IntegerField(null=True)
    PresKodu = models.CharField(null=True)
    Termin = models.DateTimeField(null=True)
    BilletTuru = models.CharField(null=True, blank=True)
    Kg = models.FloatField(null=True, verbose_name="Ek Kg")
    KalankG = models.FloatField(null=True, verbose_name="Ek Kalan Kg")
    KimTarafindan = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    Silindi = models.BooleanField(null=True)
    MsSilindi = models.BooleanField(null=True)
    Sira = models.IntegerField(null=True)
    Durumu = models.FloatField(null=True)
    Adet = models.IntegerField(null=True)
    YuzeyOzelligi = models.CharField(null=True)
    ProfilNo = models.CharField(null=True, blank=True)
    PresGrubu = models.CharField(null=True, blank=True)
    Aktif = models.BooleanField(null=True, blank=True)
     
    class Meta:
        verbose_name="EkSiparis"
        verbose_name_plural="EkSiparisler"
    
    def production_started(self):
        """
        Check if production has started for this EkSiparis.
        """
        last_eksiparis_kalip = self.eksipariskalip_set.last()  # Get the latest EkSiparisKalip entry
        if last_eksiparis_kalip:
            return last_eksiparis_kalip.Uretim == "Basla"
        return False

class EkSiparisKalip(models.Model):
    EkSiparisBilgi = models.ForeignKey(EkSiparis, on_delete=models.DO_NOTHING, null=True, blank=True)
    KalipNo = models.CharField(null=True, blank=True)
    Durum = models.CharField(null=True, blank=True)
    HataKodu = models.CharField(null=True, blank=True)
    Uretim = models.CharField(null=True, blank=True)
    UretimBitirmeSebebi = models.CharField(null=True, blank=True)
    UretimBitirmeSebebiAciklama = models.CharField(null=True ,blank=True)
    Tarih = models.DateTimeField(auto_now=True, null=True)

class LivePresFeed(models.Model):
    MakineKodu = models.CharField(null=True)
    Start = models.DateTimeField(null=True)
    Stop = models.DateTimeField(null=True)
    Parameters = models.JSONField(null=True) #kalipNo
    Events = models.CharField(null=True) #ya da ForeignKey yap
    #node-red-contrib-postgresql  --> npm install node-red-

class Termik(models.Model):
    OvenName = models.CharField(null=True)
    SampleTime = models.DateTimeField(null=True)
    Bolge1 = models.FloatField(null=True)
    OrtaBolge = models.FloatField(null=True)
    Bolge2 = models.FloatField(null=True)
    Bolge1TB = models.FloatField(null=True)
    Bolge2TB = models.FloatField(null=True)
    ProgramSet = models.CharField(null=True)
    BatchNo = models.CharField(null=True)

class YudaForm(models.Model):
    YudaNo = models.CharField(unique=True ,null=True, blank=True)
    YeniKalipNo = models.CharField(null=True, blank=True)
    OnayDurumu = models.CharField(null=True, blank=True)
    ProjeYoneticisi = models.ForeignKey(User, on_delete=models.DO_NOTHING, related_name="yuda_projeyoneticisi", blank=True, null =True)
    YudaAcanKisi = models.ForeignKey(User, on_delete=models.DO_NOTHING, related_name="yuda_acankisi", blank=True, null =True)
    Tarih = models.DateTimeField(null=True, blank=True)
    RevTarih = models.DateTimeField(null=True, blank=True) #düzenleme yapıldığındaki tarih
    GüncelTarih = models.DateTimeField(null=True, blank=True) #her yeni yorumda güncellensin
    MusteriFirmaAdi = models.CharField(null=True, blank=True)
    SonKullaniciFirma = models.CharField(null=True, blank=True)
    KullanımAlani = models.CharField(null=True, blank=True)
    CizimNo = models.CharField(null=True, blank=True)
    ProfilSip = models.CharField(null=True, blank=True) #haftalık mı aylık mı yıllık mı sipariş
    ProfilMiktarBirim = models.CharField(null=True, blank=True)
    YillikProfilSiparisiMiktar = models.CharField(null=True, blank=True)
    MusteriOdemeVadesi = models.CharField(null=True, blank=True)
    AlasimKondusyon = models.JSONField(null=True, blank=True)
    DinTolerans = models.CharField(null=True, blank=True)
    BirlikteCalisan = ArrayField(models.CharField(max_length=200), blank=True, size=3, default=list)
    MetreAgirlikTalebi = models.CharField(null=True, blank=True)
    MATmin = models.CharField(null=True, blank=True)
    MATmax = models.CharField(null=True, blank=True)
    OnemliOlculer = models.CharField(null=True, blank=True)
    YuzeyPres = models.JSONField(null=True, blank=True)
    YuzeyEloksal = models.JSONField(null=True, blank=True)
    YuzeyBoya = models.JSONField(null=True, blank=True)
    YuzeyAhsap = models.JSONField(null=True, blank=True)
    TalasliImalat = models.CharField(null=True, blank=True)
    TalasliImalatAciklama = models.CharField(null=True, blank=True)
    Paketleme = models.CharField(null=True, blank=True)
    PaketlemeAciklama = models.CharField(null=True, blank=True)
    PaketlemeBariyer = models.CharField(null=True, blank=True)  # "Var" veya "Yok"
    BariyerKodu = models.CharField(null=True, blank=True)       # isteğe bağlı, sadece Bariyer="Var" ise
    Silindi = models.BooleanField(null=True)
    Silindi_by = models.ForeignKey(User, on_delete=models.DO_NOTHING, blank=True, null =True)
    meta_data = models.JSONField(null=True, blank=True)

    def __str__(self):
        return self.YudaNo

    class Meta:
        verbose_name="YudaForm"
        verbose_name_plural="YudaForms"
        permissions = [("gorme_yuda", "Yuda Gorme Yetkisi Var"), ("yonetici_yuda", "Yuda Proje Yoneticisi"), ("acan_yuda", "Yuda Acan Kisi")]

class YudaOnay(models.Model):
    Yuda = models.ForeignKey(YudaForm, on_delete=models.DO_NOTHING, null=True, blank=True, related_name='yudaonay')
    Group = models.ForeignKey(Group, on_delete=models.DO_NOTHING, null=True, blank=True)
    Tarih = models.DateField(auto_now=True, null=True, blank=True)
    OnayDurumu = models.BooleanField(null=True, blank=True)

class YudaOnayDurum(models.Model):
    yuda_id = models.IntegerField(null=True, blank=True)
    yuda_tarih = models.DateTimeField(null=True, blank=True)
    firma_adi = models.CharField(null=True, blank=True)
    kaliphane_onay_durumu = models.IntegerField(null=True, blank=True)
    satis_onay_durumu = models.IntegerField(null=True, blank=True)
    mekanik_islem_onay_durumu = models.IntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'view1_yudadurum4'

class Yuda(models.Model):
    yuda_no = models.CharField(unique=True, blank=True, null=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, blank=True, null=True, related_name="yuda_creater")
    deleted = models.BooleanField(default=False, blank=True, null=False)
    deleted_by = models.ForeignKey(User, on_delete=models.PROTECT, blank=True, null=True, related_name="yuda_deleter")
    create_time = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    edit_time = models.DateTimeField(auto_now=True, blank=True, null=True)
    meta_data = models.JSONField(null=True, blank=True) # last_comment_time burada mı olmalı yoksa dışarıda mı olmalı
    parent = models.ForeignKey('self', on_delete=models.CASCADE, related_name='children', blank=True, null=True) # child yudaları getir-> parent_instance.children.all() 
    #  

    #YuklenenDosyalar = models.FileField(max_length=250, upload_to='media/', blank=True, null=True)

class Parameter(models.Model):
    ParentId = models.ManyToManyField("self", symmetrical=False, blank=True)
    Isim = models.CharField(null=True, blank=True)
    Tag = models.CharField(null=True, blank=True) #appname-yuda gibi

    def __str__(self):
        return self.Isim

class MyFile(models.Model):
    """ my_yuda = models.ForeignKey(YudaForm, related_name="files", on_delete=models.DO_NOTHING, null=True, blank=True)
    file_type = models.CharField(null=True, blank=True)
    file = models.FileField(upload_to='media/') """
    
class UploadFile(models.Model):
    File = models.FileField(upload_to='media/')
    FileTitle = models.CharField(null=True, blank=True)
    FileSize = models.IntegerField(null=True, blank=True)
    FileModel = models.CharField(null=True, blank=True)
    FileModelId = models.CharField(null=True, blank=True)
    UploadDate = models.DateField(auto_now=True, null=True, blank=True)
    UploadedBy = models.ForeignKey(User, on_delete=models.DO_NOTHING, related_name="file_uploaded_by", blank=True, null =True)
    OriginFile = models.ForeignKey("self", on_delete=models.DO_NOTHING, blank =True, null=True)
    Note = models.CharField(null=True, blank=True)
    meta_data = models.JSONField(null=True, blank=True)

    def __str__(self):
        return self.File

COMMENT_VISIBILITY_CHOICES = [
    ('everyone', 'Herkes'),
    ('only_me', 'Sadece Ben'),
    ('specific_users', 'Belirli Kullanıcılar'),
    ('specific_groups', 'Belirli Gruplar'),
]

class Comment(models.Model):
    Kullanici = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    FormModel = models.CharField(null=True, blank=True)
    FormModelId = models.CharField(null=True, blank=True)
    Kategori = models.CharField(null=True, blank=True)
    Tarih = models.DateTimeField(null=True, blank=True)
    EditTarih = models.DateTimeField(null=True, blank=True)
    Aciklama = models.CharField(null=True, blank=True)
    ReplyTo = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='replies')
    Silindi = models.BooleanField(default=False ,null=True, blank=True)
    ViewedUsers = models.ManyToManyField(User, related_name='viewed_comments', blank=True)  # Field to track viewed users
    IsPinned = models.BooleanField(default=False, null=True, blank=True)
    OriginId = models.IntegerField(null=True, blank=True)  # ProfilNoya Sabitle denildiğinde orijinal yorumun ID'si
    # --- Visibility control ---
    visibility = models.CharField(
        max_length=20,
        choices=COMMENT_VISIBILITY_CHOICES,
        default='everyone',
        null=True, blank=True
    )
    visibility_users = models.ManyToManyField(
        User, related_name='permitted_comments', blank=True,
        help_text="'specific_users' görünürlüğünde bu yorumu görebilecek kullanıcılar"
    )
    visibility_groups = models.ManyToManyField(
        Group, related_name='permitted_comments', blank=True,
        help_text="'specific_groups' görünürlüğünde bu yorumu görebilecek gruplar"
    )

    def mark_viewed(self, user):
        """
        Mark a comment as viewed by a user.
        """
        self.ViewedUsers.add(user)

class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    new_made_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_notifications', null=True)
    message = models.CharField(max_length=255)
    subject = models.CharField(max_length=255, null=True)
    where_id = models.IntegerField(null=True, blank=True)
    is_read = models.BooleanField(default=False, null=True, blank=True)
    is_marked = models.BooleanField(default=False, null=True, blank=True)
    col_marked = models.CharField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

class UretimBasilanBillet(models.Model):
    Siralama = models.IntegerField(null=True, blank=True)
    KalipNo = models.CharField(max_length=250, null=True, blank=True)
    PresKodu = models.CharField(max_length=20, null=True, blank=True)
    Sure = models.IntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'UretimBasilanBillet'

class LastProcessEmail(models.Model):
    email_id = models.CharField(max_length=255, null=True)

    def __str__(self):
        return self.email_id
    
class LastCheckedUretimRaporu(models.Model):
    Siralama = models.IntegerField(null=True)
    TarihSaat = models.DateTimeField(auto_now_add=True, null=True, blank=True)

class IO_List(models.Model):
    line = models.CharField(max_length=250, null=True, blank=True)
    unit = models.CharField(max_length=250, null=True, blank=True)
    ip = models.CharField(max_length=250, null=True, blank=True)
    label = models.CharField(max_length=250, null=True, blank=True)
    address = models.CharField(max_length=250, null=True, blank=True)
    protocol = models.CharField(max_length=250, null=True, blank=True)
    writable = models.BooleanField(null=True, blank=True)
    frequency = models.IntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'IO_List'

class Recipe(models.Model):
    datetime = models.DateTimeField(auto_now=True)
    profile_number = models.CharField(max_length=250, null=True, blank=True)
    parameters = models.JSONField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'Recipe'

# class WorkCenter(models.Model):
#     name = models.CharField(max_length=250, null=True, blank=True)
#     capacity = models.FloatField(null=True, blank=True)
#     personel_count = models.IntegerField(null=True, blank=True)
#     setup_time = models.FloatField(null=True, blank=True)
#     cleanup_time = models.FloatField(null=True, blank=True)

#     def __str__(self):
#         return self.name
    
# class Operation(models.Model):
#     operation_name = models.CharField(max_length=250, null=True, blank=True)
#     work_center = models.ForeignKey(WorkCenter, on_delete=models.CASCADE, null=True, blank=True)
#     operation_time = models.FloatField(null=True, blank=True)

#     def __str__(self):
#         return self.operation_name
    
# class Product(models.Model):
#     product_name = models.CharField(max_length=250, null=True, blank=True)
#     product_type = models.CharField(null=True, blank=True)
#     unit_of_measure = models.ForeignKey(UnitOfMeasure, on_delete=models.CASCADE, null=True, blank=True)

class Personel(models.Model): # bölümü eklemeli miyim
    first_name = models.CharField(max_length=250, null=True, blank=True)
    last_name = models.CharField(max_length=250, null=True, blank=True)
    email = models.CharField(max_length=250, null=True, blank=True)
    department = models.CharField(max_length=250, null=True, blank=True)
    phone_number = models.CharField(max_length=20, null=True, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    date_joined = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name='Personel'
        verbose_name_plural='Personeller'


class KaliphaneIsEmri(models.Model):
    KartNo = models.CharField(primary_key=True, blank=True)
    Kimlik = models.IntegerField(null=True, blank=True) #UrtKimlik aynı olanların kimlikleri, unique değil
    UrtKimlik = models.IntegerField(null=True, blank=True)
    Tree_StokKodu = models.CharField(null=True, blank=True) # ProfilNo
    StokKodu = models.CharField(null=True, blank=True)
    OperasyonGrupKodu = models.CharField(null=True, blank=True)
    OperasyonKodu = models.CharField(null=True, blank=True)
    OperasyonAdi = models.CharField(null=True, blank=True)
    Durum = models.CharField(null=True, blank=True)
    Bolum = models.CharField(null=True, blank=True)
    UrtSiparisNo = models.CharField(null=True, blank=True)
    Operasyon = models.CharField(null=True, blank=True)
    SiparisNo = models.CharField(null=True, blank=True)
    Aciklama = models.CharField(null=True, blank=True)
    Varyant1 = models.CharField(null=True, blank=True) # pres
    Varyant2 = models.CharField(null=True, blank=True) # figür
    Varyant3 = models.CharField(null=True, blank=True) # çap
    Varyant4 = models.CharField(null=True, blank=True) # hazne
    Varyant5 = models.CharField(null=True, blank=True) # sadece kalıp
    Varyant6 = models.CharField(null=True, blank=True) # kapak
    Varyant7 = models.CharField(null=True, blank=True) # köprü
    Varyant8 = models.CharField(null=True, blank=True) # destek
    Varyant9 = models.CharField(null=True, blank=True) # yan no
    Varyant10 = models.CharField(null=True, blank=True) # bolster
    Varyant11 = models.CharField(null=True, blank=True) # mühre paket boy

    class Meta:
        managed = False
        db_table = 'View_URT_IsEmri'  # KALIPHANE 'kh' db

class DieInfo(models.Model):
    die_no = models.CharField(primary_key=True, max_length=64)
    profil_no = models.CharField(max_length=64, null=True, blank=True)
    meta_data = models.JSONField(null=True, blank=True, default=dict)

    class Meta:
        # DieInfo edit yetkisi
        permissions = [("edit_dieinfo", "DieInfo Düzenleme Yetkisi")]


# ─── İntralogistik / Fabrika İçi Transfer Takip ───────────────────────────────

class TransitTransfer(models.Model):
    STATUS_CHOICES = [
        ('IN_TRANSIT', 'Yolda'),
        ('REJECTED', 'Reddedildi / İade'),
        ('COMPLETED', 'Tamamlandı'),
    ]
    ISLEM_SONUCU_CHOICES = [
        ('KABUL', 'Kabul'),
        ('SARTLI_KABUL', 'Şartlı Kabul'),
        ('RET', 'Ret'),
    ]
    kaynak_lokasyon = models.ForeignKey(
        Location, on_delete=models.CASCADE,
        related_name='transfer_kaynak', verbose_name='Kaynak Lokasyon'
    )
    hedef_lokasyon = models.ForeignKey(
        Location, on_delete=models.CASCADE,
        related_name='transfer_hedef', verbose_name='Hedef Lokasyon'
    )
    durum = models.CharField(
        max_length=20, choices=STATUS_CHOICES,
        default='IN_TRANSIT', verbose_name='Durum'
    )
    islem_sonucu = models.CharField(
        max_length=20, choices=ISLEM_SONUCU_CHOICES,
        null=True, blank=True, verbose_name='İşlem Sonucu'
    )
    baslatan = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='baslattigi_transferler', verbose_name='Başlatan'
    )
    olusturma_tarihi = models.DateTimeField(auto_now_add=True, verbose_name='Oluşturma Tarihi')
    guncelleme_tarihi = models.DateTimeField(auto_now=True, verbose_name='Güncelleme Tarihi')

    class Meta:
        verbose_name = 'Transfer'
        verbose_name_plural = 'Transferler'
        ordering = ['-olusturma_tarihi']

    def __str__(self):
        return f"#{self.pk} {self.kaynak_lokasyon} → {self.hedef_lokasyon}"


class TransferMessage(models.Model):
    transfer = models.ForeignKey(
        TransitTransfer, on_delete=models.CASCADE,
        related_name='mesajlar', verbose_name='Transfer'
    )
    yazar = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name='Yazar'
    )
    mesaj_metni = models.TextField(null=True, blank=True, verbose_name='Mesaj')
    # Fotoğraflar mevcut UploadFile modeli üzerinden saklanır:
    # FileModel='TransferMessage', FileModelId=<bu_mesaj.id>
    sistem_mesaji = models.BooleanField(default=False, verbose_name='Sistem Mesajı mı?')
    olusturma_tarihi = models.DateTimeField(auto_now_add=True, verbose_name='Oluşturma Tarihi')

    class Meta:
        verbose_name = 'Transfer Mesajı'
        verbose_name_plural = 'Transfer Mesajları'
        ordering = ['olusturma_tarihi']

    def __str__(self):
        return f"Mesaj #{self.pk} — Transfer #{self.transfer_id}"

class UretimPartiAnaliz(models.Model):
    StokKodu = models.CharField(max_length=250, null=True, blank=True)
    StokCinsi = models.CharField(max_length=250, null=True, blank=True)
    PartiNo = models.CharField(max_length=250, null=True, blank=True)
    Fe = models.FloatField(null=True, blank=True)
    Si = models.FloatField(null=True, blank=True)
    Cu = models.FloatField(null=True, blank=True)
    Mn = models.FloatField(null=True, blank=True)
    Mg = models.FloatField(null=True, blank=True)
    Zn = models.FloatField(null=True, blank=True)
    Ti = models.FloatField(null=True, blank=True)
    Cr = models.FloatField(null=True, blank=True)
    Ni = models.FloatField(null=True, blank=True)
    Ga = models.FloatField(null=True, blank=True)
    V = models.FloatField(null=True, blank=True)
    Zr = models.FloatField(null=True, blank=True)
    Al = models.FloatField(null=True, blank=True)
    Cap = models.FloatField(null=True, blank=True)
    Aciklama = models.CharField(max_length=250, null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'View095_UretimPartiAnaliz'

# Register the YUDA offer models with this Django app.
from .yuda_offer_models import (BolsterCatalogPrice, BolsterSize, DieCandidate, DieCatalogPrice, DieSize, YudaOffer, YudaOfferEvent)
