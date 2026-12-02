from django import forms
from django.forms import BaseModelFormSet
from django.core.exceptions import ValidationError

from .yuda_offer_models import BolsterCatalogPrice, BolsterSize, DieCandidate, DieCatalogPrice, DieSize

CURRENCIES = ('EUR', 'USD', 'TRY')


class CandidateForm(forms.ModelForm):
    currency = forms.ChoiceField(
        label='Para birimi', required=False,
        choices=[('', 'Seçin'), *((code, code) for code in CURRENCIES)],
        widget=forms.Select(attrs={'aria-label': 'Kalıp para birimi'}),
    )

    class Meta:
        model = DieCandidate
        fields = ('drawing', 'technical', 'weight', 'figures', 'die', 'kind', 'has_bolster',
                  'bolster', 'category', 'die_list_price', 'die_price', 'bolster_list_price',
                  'bolster_price', 'description')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['die'].queryset = DieSize.objects.filter(active=True)
        self.fields['bolster'].queryset = BolsterSize.objects.filter(active=True, die__active=True)
        # The browser builds dependent lists from the catalog JSON. Django still validates IDs.
        self.fields['die'].widget = forms.HiddenInput()
        self.fields['bolster'].widget = forms.HiddenInput()
        for field in self.fields.values():
            if not field.widget.is_hidden:
                field.widget.attrs['class'] = 'form-control form-control-sm'

    def clean(self):
        data = super().clean()
        die, bolster, has_bolster = (data.get(key) for key in ('die', 'bolster', 'has_bolster'))
        if bolster and (has_bolster is not True or not die or bolster.die_id != die.id):
            self.add_error('bolster', 'Bu bolster seçilen pres ve kalıp ölçüsüyle uyumlu değil.')
        if has_bolster is not True and any(data.get(key) is not None for key in
                                          ('bolster_list_price', 'bolster_price')):
            self.add_error('bolster_price', 'Bolster fiyatı için önce Bolster Var seçin.')
        if has_bolster and not bolster:
            self.add_error('bolster', 'Uyumlu bir bolster seçin.')
        if die and data.get('kind'):
            price = DieCatalogPrice.objects.filter(die=die, kind=data['kind'],
                                                   category=data.get('category', '')).first()
            self.apply_price(data, 'die', price)
        if bolster and has_bolster:
            price = BolsterCatalogPrice.objects.filter(bolster=bolster).first()
            self.apply_price(data, 'bolster', price)
        return data

    def apply_price(self, data, prefix, entry):
        if entry and entry.price is not None:
            list_key, offer_key = f'{prefix}_list_price', f'{prefix}_price'
            if data.get(list_key) is None:
                data[list_key] = entry.price
            if data.get(offer_key) is None:
                data[offer_key] = data[list_key]


class ScopedCandidateFormSet(BaseModelFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        form.fields['id'].queryset = self.get_queryset()

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        expected = {obj.pk for obj in self.get_queryset()}
        initial = [form.cleaned_data.get('id') for form in self.initial_forms]
        if len(initial) != len(expected) or {obj.pk for obj in initial if obj} != expected:
            raise ValidationError('Kalıp listesi değişti. Sayfayı yenileyip tekrar deneyin.')
        if any(form.cleaned_data.get('id') for form in self.extra_forms):
            raise ValidationError('Yeni satırlarda mevcut bir kayıt kullanılamaz.')


CandidateFormSet = forms.modelformset_factory(
    DieCandidate, form=CandidateForm, formset=ScopedCandidateFormSet, extra=0,
    max_num=60, validate_max=True, absolute_max=70,
)


def validate_selection(candidates, selected):
    if not selected or any(str(candidate.pk) not in candidates for candidate in selected):
        raise ValidationError('Teklif için bu YUDA’ya ait kalıpları seçin.')
    if any(not candidate.offerable or not candidate.die.active or
           (candidate.bolster_id and not candidate.bolster.active) for candidate in selected):
        raise ValidationError('Seçili kalıplarda teknik onay, figür sayısı, uyumlu ölçü ve fiyat gerekli.')
