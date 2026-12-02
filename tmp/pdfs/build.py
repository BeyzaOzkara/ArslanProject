from pathlib import Path
from io import BytesIO
import re, subprocess
from xml.sax.saxutils import escape
import pdfplumber
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
from PIL import Image

BASE=Path(__file__).resolve().parent
SRC=Path(r'C:\Users\beyza.ozkara\Desktop\beyza\translatetotr.pdf')
OUT=BASE.parent.parent/'output/pdf/translatetotr_turkce.pdf'
pdfmetrics.registerFont(TTFont('Arial',r'C:\Windows\Fonts\arial.ttf'))
pdfmetrics.registerFont(TTFont('ArialBold',r'C:\Windows\Fonts\arialbd.ttf'))
source=PdfReader(SRC); pl=pdfplumber.open(SRC)
parts=re.split(r'\n===(\d+)\n', (BASE/'tr.txt').read_text(encoding='utf-8'))
texts={1:parts[0]}
for i in range(1,len(parts),2): texts[int(parts[i])]=parts[i+1]
def para(c,t,x,y,width,size=10,bold=False):
    p=Paragraph(escape(t),ParagraphStyle('p',fontName='ArialBold' if bold else 'Arial',fontSize=size,leading=size*1.36,spaceAfter=5))
    _,h=p.wrap(width,800);p.drawOn(c,x,842-y-h);return h
def white(c,x,y,w,h):
    c.setFillColorRGB(1,1,1);c.rect(x,842-y-h,w,h,fill=1,stroke=0);c.setFillColorRGB(0,0,0)
def footer(c,n):
    c.setFont('Arial',8);c.setFillColorRGB(.35,.35,.35);c.drawString(48,28,'75 sayılı Düzenleme | Türkçe çeviri');c.drawRightString(547,28,str(n));c.setFillColorRGB(0,0,0)
def figure(n,box):
    prefix=BASE/f'fig{n}'
    subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-r','120','-png',str(SRC),str(prefix)],check=True,capture_output=True)
    p=next(BASE.glob(f'fig{n}-*.png'));im=Image.open(p);sx=im.width/595;sy=im.height/842
    im.crop(tuple(int(v*(sx if j%2==0 else sy)) for j,v in enumerate(box))).save(BASE/f'crop{n}.png')
for n,box in [(17,(55,165,530,590)),(20,(110,160,475,335)),(41,(105,225,510,442))]:figure(n,box)
writer=PdfWriter()
notes='1 Normal karayolu kullanımı. 2 Özel kullanım ve kar lastikleri. 3 P hız kategorisi dahil normal karayolu kullanımı. 4 P üzeri hız kategorilerinde normal karayolu kullanımı ve kar lastikleri. 5 Özel kullanım.'
for n in range(1,43):
    buf=BytesIO();c=canvas.Canvas(buf,pagesize=(595,842))
    if 22<=n<=33 or n==38:
        # Preserve the source numerical tables, including merged cells and alignment.
        white(c,0,0,595,90);para(c,'75 sayılı Düzenleme - Türkçe çeviri',48,36,499,10,True)
        words=pl.pages[n-1].extract_words()
        if n in [22,23]:
            top=next(w['top'] for w in words if w['text']=='A')
            white(c,40,90,520,top-92)
            para(c,'Ek 4 - Yük kapasitesi endeksi / azami kütle karşılıkları',48,94,500,12,True)
            if n==22:para(c,'A = Yük kapasitesi endeksi     B = Karşılık gelen azami kütle (kg)',48,153,500,10)
        elif n==38:
            white(c,42,90,510,183)
            para(c,'Ek 8 - Farklı hızlarda lastik yük kapasiteleri',48,98,500,13,True)
            para(c,'Yük taşıma kapasitesindeki değişim (%)',96,151,450,11)
            for x,y,w,t in [(48,195,55,'Hız (km/h)'),(113,195,56,'Moped'),(174,195,140,'Jant çapı kodu 12 ve altı'),(337,195,190,'Jant çapı kodu 13 ve üzeri'),(188,223,130,'Hız simgesi'),(364,223,140,'Hız simgesi')]:para(c,t,x,y,w,8)
            for w in words:
                if w['text'] in ['See','column','above']:
                    # Clear complete English labels, then replace them below.
                    white(c,w['x0']-1,w['top']-1,w['x1']-w['x0']+2,w['bottom']-w['top']+2)
            for w in words:
                if w['text']=='See':
                    white(c,w['x0']-1,w['top']-1,68,15);para(c,'J sütununa bakınız',w['x0'],w['top'],77,7)
            para(c,'P ve üzeri',483,246,60,7)
        else:
            drows=[w['top'] for w in words if w['text']=='D.min']
            titles={24:'Ek 5 - Lastik boyut gösterimi ve boyutları | Tablo 1: Motosiklet lastikleri, jant çapı kodu 12 ve altı',25:'Tablo 1 (devamı)',26:'Tablo 2 - Motosiklet lastikleri, normal kesit boyutları',27:'Tablo 2 (devamı)',28:'Tablo 3 - Motosiklet lastikleri, normal kesit boyutları',29:'Tablo 3 (devamı)',30:'Tablo 3 (devamı)',31:'Tablo 4 - Motosiklet lastikleri, düşük kesit boyutları',32:'Tablo 5 - Motosiklet türevleri için lastikler [1]',33:'Tablo 7 - Motosiklet lastikleri, Amerikan lastiklerinin boyutları ve ölçüleri'}
            for j,dy in enumerate(drows):
                start=90 if j==0 else (430 if n==25 else 403)
                white(c,40,start,520,dy-start-1)
                title=titles[n] if j==0 else ('Tablo 1a - Moped lastikleri, jant çapı kodu 12 ve altı' if n==25 else 'Tablo 6 - Motosiklet lastikleri, düşük basınç boyutları')
                if dy-start>65:para(c,title,48,start+3,500,10,True)
                # Match the existing column groups so all numerical values stay unchanged.
                for x,width,t in [(48,93,'Lastik boyutu'),(144,72,'Ölçüm jantı genişliği (kod)'),(224,148,'Dış çap (mm)'),(381,66,'Kesit genişliği (mm)'),(451,96,'Azami toplam genişlik (mm)')]:
                    para(c,t,x,dy-33,width,7)
            fy={25:638,27:407,30:342,31:415,32:609}.get(n)
            if fy:
                white(c,43,fy-2,510,100)
                t='1 Normal karayolu kullanımı.' if n==25 else ('1 Normal karayolu kullanımı. 2 Özel kullanım ve kar lastikleri.' if n==27 else notes)
                if n==32:t='[1] Bu Düzenlemeye Ek 8’in yürürlüğe girdiği tarihten itibaren bu lastikler için 75 sayılı Düzenleme kapsamında yeni onay verilmemelidir. Bu lastik boyutları artık 54 sayılı Düzenleme, Ek 5, Kısım I, Tablo A kapsamındadır.'
                para(c,t,48,fy,499,8)
        white(c,0,730,595,112);footer(c,n);c.save();p=source.pages[n-1];p.merge_page(PdfReader(buf).pages[0]);writer.add_page(p)
    else:
        c.setFont('Arial',8);c.setFillColorRGB(.4,.4,.4);c.drawString(48,811,'E/ECE/324/Rev.1/Add.74/Rev.2 | E/ECE/TRANS/505/Rev.1/Add.74/Rev.2');c.setFillColorRGB(0,0,0)
        lines=texts[n].strip().splitlines();size=10.4
        figheight={17:465,20:195,41:265}.get(n,0)
        while True:
            heights=[]
            for i,t in enumerate(lines):
                p=Paragraph(escape(t),ParagraphStyle('p',fontName='ArialBold' if i==0 else 'Arial',fontSize=size+1 if i==0 else size,leading=size*1.36))
                heights.append(p.wrap(499,900)[1]+6)
            if sum(heights)+figheight<730 or size<7.3:break
            size-=.2
        y=62
        for i,t in enumerate(lines):
            y+=para(c,t,48,y,499,size+1 if i==0 else size,i==0)+6
        if figheight:
            ip=BASE/f'crop{n}.png';im=Image.open(ip);width=min(490,figheight*im.width/im.height);h=width*im.height/im.width
            c.drawImage(str(ip),(595-width)/2,842-y-h-8,width,h)
        footer(c,n);c.save();writer.add_page(PdfReader(buf).pages[0])
OUT.parent.mkdir(parents=True,exist_ok=True)
with OUT.open('wb') as f:writer.write(f)
print(OUT)
print('Pages:',len(writer.pages))

