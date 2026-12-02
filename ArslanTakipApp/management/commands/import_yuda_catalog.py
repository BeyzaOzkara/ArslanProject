
import re
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from ArslanTakipApp.yuda_offer_models import BolsterSize, DieSize


NUMBER = r'\d+(?:[.,]\d{1,3})?'
SIZE = re.compile(rf'\s*Ø?\s*({NUMBER})\s*[x×]\s*({NUMBER})\s*(?:mm)?\s*', re.I)
RING = re.compile(rf'(?:(\d{{4}})\s*:\s*)?({NUMBER})\s*(?:mm\s*)?r[iİı]ng', re.I)
PRESSES = ('Y.1100', 'E.1100-1200', '1600', '2750', '4000', '4500')
MARKS = {'X', 'M', 'K', 'MT'}


def decimal(value):
    return Decimal(value.replace(',', '.'))


def dimensions(cell):
    match = SIZE.fullmatch(str(cell.value))
    if not match:
        raise CommandError(f'{cell.coordinate}: geçersiz ölçü {cell.value!r}')
    result = tuple(decimal(value) for value in match.groups())
    if any(value <= 0 or value >= 100000 for value in result):
        raise CommandError(f'{cell.coordinate}: ölçü aralık dışında')
    return result


def fill_key(cell):
    fill = cell.fill
    if hasattr(fill, 'stop'):
        return ('gradient', fill.degree, tuple(
            (stop.position, stop.color.type, stop.color.value, round(stop.color.tint, 2))
            for stop in fill.stop
        ))
    color = fill.fgColor
    return (fill.patternType, color.type, color.value, round(color.tint, 2))


def ring_values(cell, eligible, warn):
    if not cell.comment:
        return {}
    note = cell.comment.text.strip()
    values = {}
    conflicts = set()
    for press, value in RING.findall(note):
        if not press and len(eligible) == 1:
            press = next(iter(eligible))
        if press not in eligible:
            warn(f'{cell.coordinate}: Ring için pres doğrulanamadı ({note!r})')
            continue
        value = decimal(value)
        if press in values and values[press] != value:
            conflicts.add(press)
        values[press] = value
    if not values or conflicts:
        warn(f'{cell.coordinate}: yorum incelenmeli ({note!r})')
    return {press: value for press, value in values.items() if press not in conflicts}


def parse_sheet(sheet, warn):
    headers = sheet[3][7:13]
    if any(not str(cell.value).strip().endswith(f'({press})') for cell, press in zip(headers, PRESSES)):
        raise CommandError('H3:M3 pres başlıkları beklenen katalog düzeniyle eşleşmiyor.')
    colors = {fill_key(cell): press for cell, press in zip(headers, PRESSES)}
    dies, bolsters = {}, {}
    for row in sheet.iter_rows(min_row=4, min_col=7, max_col=20):
        size, *cells = row
        if size.value is None and not any(cell.value is not None for cell in cells):
            continue
        diameter, length = dimensions(size)
        if 'KULLANIM DIŞI' in str(cells[0].value):
            warn(f'{size.coordinate}: kullanım dışı ölçü {size.value}')
            continue
        if size.font.color and size.font.color.type == 'rgb' and size.font.color.value.endswith('FF0000'):
            warn(f'{size.coordinate}: kırmızı ölçü yazısının anlamı belgelenmemiş ({size.value})')
        eligible = {}
        for press, cell in zip(PRESSES, cells[:6]):
            mark = str(cell.value or '').strip().upper()
            if mark in MARKS:
                key = (press, diameter, length)
                if key in dies:
                    raise CommandError(f'{cell.coordinate}: yinelenen pres ve kalıp ölçüsü')
                eligible[press] = key
                dies[key] = (cell.coordinate, ring_values(cell, {press}, warn).get(press))
            elif mark:
                warn(f'{cell.coordinate}: tanınmayan uygunluk işareti {mark!r}')
        for cell in cells[6:]:
            if cell.value is None:
                if cell.comment:
                    warn(f'{cell.coordinate}: boş bolster hücresinde yorum {cell.comment.text.strip()!r}')
                continue
            bolster = dimensions(cell)
            rings = ring_values(cell, eligible, warn)
            color = fill_key(cell)
            matched = colors.get(color)
            if color[0] is None and len(eligible) != 1:
                matched = None
            if color[0] == 'gradient' or matched not in eligible or (rings and matched not in rings):
                warn(f'{cell.coordinate}: renk eşleşmesi belirsiz {color!r}; Ring ile doğrulanan presler: {", ".join(rings) or "yok"}')
                matched = None
            presses = set(rings)
            if matched and not cell.comment:
                presses.add(matched)
            for press in presses:
                key = (eligible[press], *bolster)
                if key in bolsters:
                    raise CommandError(f'{cell.coordinate}: yinelenen bolster eşleşmesi')
                bolsters[key] = (cell.coordinate, rings.get(press), cell.comment.text if cell.comment else '')
    return dies, bolsters


class Command(BaseCommand):
    help = 'YUDA teknik kataloğunu inceler; --apply ile doğrulanan eşleşmeleri aktarır.'

    def add_arguments(self, parser):
        parser.add_argument('workbook')
        parser.add_argument('--apply', action='store_true')

    def handle(self, workbook, apply, **kwargs):
        try:
            book = load_workbook(workbook, data_only=True)
            try:
                dies, bolsters = parse_sheet(book['Sayfa1'], self.stderr.write)
            finally:
                book.close()
        except (OSError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        if not dies:
            raise CommandError('İşaretli pres/kalıp eşleşmesi bulunamadı.')
        self.stdout.write(f'{len(dies)} pres/kalıp, {len(bolsters)} bolster eşleşmesi.')
        if apply:
            self.save_catalog(dies, bolsters)
        else:
            self.stdout.write('İnceleme tamamlandı. Kaydetmek için --apply kullanın.')

    @transaction.atomic
    def save_catalog(self, dies, bolsters):
        # Only deactivate records owned by this workbook importer.
        DieSize.objects.filter(source__startswith='Sayfa1!').update(active=False)
        BolsterSize.objects.filter(source__startswith='Sayfa1!').update(active=False)
        sizes = {}
        for (press, diameter, length), (cell, ring) in dies.items():
            sizes[(press, diameter, length)], _ = DieSize.objects.update_or_create(
                press=press, diameter=diameter, length=length,
                defaults={'active': True, 'source': f'Sayfa1!{cell}', 'ring': ring},
            )
        for (die, diameter, length), (cell, ring, note) in bolsters.items():
            BolsterSize.objects.update_or_create(
                die=sizes[die], diameter=diameter, length=length,
                defaults={'active': True, 'source': f'Sayfa1!{cell}', 'ring': ring, 'note': note},
            )
