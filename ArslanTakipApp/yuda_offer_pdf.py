from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .sevkiyat_pdf import register_turkish_pdf_font


def build_offer_pdf(snapshot):
    register_turkish_pdf_font()
    normal = ParagraphStyle('offer', fontName='SevkiyatFont', fontSize=10, leading=15)
    heading = ParagraphStyle('offer_title', parent=normal, fontSize=16, leading=21)

    def line(value, style=normal):
        return Paragraph(escape(str(value)), style)

    story = [line(f"Kalıp Teklifi · {snapshot['reference']}", heading),
             line(f"YUDA {snapshot['yuda']} · {snapshot['customer']}"),
             line(snapshot['date']), Spacer(1, 14)]
    for row in snapshot['rows']:
        currency = row.get('currency') or snapshot['currency']
        story.extend([
            line(f"{row['drawing']} · {row['kind']} · {row['die']} · Figür: {row['figures']}"),
            line(f"Bolster: {row['bolster'] or 'Yok'} · Kategori: {row['category'] or '—'}"),
            line(f"Gramaj: {row['weight'] or '—'} kg/m · Kalıp Ring: {row['ring'] or '—'} mm"),
            line(f"Kalıp: {row['die_price']} {currency} · Bolster: "
                 f"{row['bolster_price'] or '—'} · Toplam: {row['total']} {currency}"),
            line(row['description']) if row['description'] else Spacer(1, 1),
            Spacer(1, 10),
        ])
    totals = snapshot.get('totals') or {snapshot['currency']: snapshot['total']}
    for currency, total in totals.items():
        story.append(line(f"Teklif toplamı: {total} {currency}", heading))
    stream = BytesIO()
    SimpleDocTemplate(stream, pagesize=A4, title=snapshot['reference']).build(story)
    return stream.getvalue()
