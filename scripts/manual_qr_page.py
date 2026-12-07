"""A one-page PDF with a QR code for the teachers' manual, to show or print.

Writes docs/manual-qr.pdf: the Orbital Reach logo, and a QR code for
https://orbital-reach.github.io/manual/ with the address under it. Letter,
landscape, so it fills a screen and prints on one sheet.

qrcode and reportlab are not installed system-wide here, so run it from a
venv of its own:

    python3 -m venv /tmp/qrvenv && /tmp/qrvenv/bin/pip install qrcode reportlab
    /tmp/qrvenv/bin/python scripts/manual_qr_page.py

Its fonts are Lato, from /usr/share/fonts/truetype/lato/ (fonts-lato).
"""
import random
import sys
from pathlib import Path

import qrcode
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import letter, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

URL = 'https://orbital-reach.github.io/manual/'
SHOWN_URL = 'orbital-reach.github.io/manual'
REPO = Path(__file__).resolve().parent.parent
LOGO = str(REPO / 'src/arm_station/arm_station/resources/branding/orbital_reach_logo.png')
OUT = sys.argv[1] if len(sys.argv) > 1 else str(REPO / 'docs/manual-qr.pdf')

NIGHT = HexColor('#0b1026')  # the manual's hero background (extra.css)
NAVY = HexColor('#0b1026')
SKY = HexColor('#4fc3f7')    # a light blue, after the manual's accent
PALE = HexColor('#c5d3f5')

FONTS = '/usr/share/fonts/truetype/lato/'
for name in ('Black', 'Bold', 'Regular'):
    pdfmetrics.registerFont(TTFont('Lato-' + name, FONTS + 'Lato-%s.ttf' % name))

W, H = landscape(letter)
c = canvas.Canvas(OUT, pagesize=(W, H))
c.setTitle("Orbital Reach Robot Arm - Teachers' Manual")
c.setAuthor('Orbital Reach')
c.setSubject(URL)

# Night sky, a little lighter towards the middle.
c.setFillColor(NIGHT)
c.rect(0, 0, W, H, fill=1, stroke=0)
c.saveState()
p = c.beginPath()
p.rect(0, 0, W, H)
c.clipPath(p, stroke=0, fill=0)
c.radialGradient(W * 0.32, H * 0.62, W * 0.55,
                 (HexColor('#1b2a6b'), NIGHT), extend=True)
c.restoreState()

# Stars: the same ones every time.
rng = random.Random(7)
c.saveState()
for _ in range(170):
    x, y = rng.uniform(0, W), rng.uniform(0, H)
    r = rng.choice((0.35, 0.45, 0.6, 0.6, 0.8, 1.0))
    c.setFillColor(Color(1, 1, 1, alpha=rng.uniform(0.25, 0.8)))
    c.circle(x, y, r, fill=1, stroke=0)
c.restoreState()


def sparkle(x, y, size, alpha=0.9):
    """A four-pointed star like the one in the logo."""
    c.saveState()
    c.setFillColor(Color(0.85, 0.95, 1, alpha=alpha))
    s, t = size, size * 0.16
    path = c.beginPath()
    path.moveTo(x, y + s)
    path.curveTo(x + t * 0.4, y + t, x + t, y + t * 0.4, x + s, y)
    path.curveTo(x + t, y - t * 0.4, x + t * 0.4, y - t, x, y - s)
    path.curveTo(x - t * 0.4, y - t, x - t, y - t * 0.4, x - s, y)
    path.curveTo(x - t, y + t * 0.4, x - t * 0.4, y + t, x, y + s)
    path.close()
    c.drawPath(path, fill=1, stroke=0)
    c.restoreState()


for x, y, s in ((W - 40, H - 46, 9), (470, 70, 6), (26, 262, 5), (455, H - 40, 5)):
    sparkle(x, y, s)

# An orbit swoosh behind everything, after the logo's.
c.saveState()
c.setLineCap(1)
for width, alpha in ((9, 0.05), (4, 0.10), (1.6, 0.35)):
    c.setStrokeColor(Color(0.31, 0.76, 0.97, alpha=alpha))
    c.setLineWidth(width)
    c.bezier(-20, 150, 220, 40, 620, 10, W + 20, 210)
c.restoreState()

# Left column: logo, title, what the manual holds.
LX, COL_W = 54, 390
logo_w = 380
logo_h = logo_w * 693 / 1151
logo_top = H - 40
c.setFillAlpha(1)
c.drawImage(LOGO, LX - 8, logo_top - logo_h, width=logo_w, height=logo_h,
            mask='auto', preserveAspectRatio=True)

y = logo_top - logo_h - 38
c.setFillColor(SKY)
c.setFont('Lato-Bold', 11.5)
c.drawString(LX, y, 'ROBOT ARM EXHIBIT', charSpace=3.2)
y -= 42
c.setFillColor(HexColor('#ffffff'))
c.setFont('Lato-Black', 40)
c.drawString(LX, y, "Teachers' Manual")
y -= 14
c.setStrokeColor(SKY)
c.setLineWidth(2.2)
c.line(LX + 1, y, LX + 64, y)

items = (
    'Switching the exhibit on and off',
    'Running missions with a class',
    'What to do when something goes wrong',
)
y -= 30
c.setFont('Lato-Regular', 15)
for item in items:
    c.setFillColor(SKY)
    c.circle(LX + 4, y + 5, 2.6, fill=1, stroke=0)
    c.setFillColor(PALE)
    c.drawString(LX + 18, y, item)
    y -= 25

# Right column: the QR code on a white card.
qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=0)
qr.add_data(URL)
qr.make(fit=True)
matrix = qr.get_matrix()
n = len(matrix)

CARD_W, CARD_H = 290, 400
cx = W - 54 - CARD_W
cy = (H - CARD_H) / 2 + 4

# A soft glow around the card.
for grow, alpha in ((22, 0.05), (14, 0.08), (7, 0.12)):
    c.setFillColor(Color(0.31, 0.76, 0.97, alpha=alpha))
    c.roundRect(cx - grow, cy - grow, CARD_W + 2 * grow, CARD_H + 2 * grow,
                18 + grow, fill=1, stroke=0)
c.setFillColor(HexColor('#ffffff'))
c.roundRect(cx, cy, CARD_W, CARD_H, 18, fill=1, stroke=0)

c.setFillColor(NAVY)
c.setFont('Lato-Black', 19)
c.drawCentredString(cx + CARD_W / 2, cy + CARD_H - 40, 'Scan to open the manual')
c.setFillColor(HexColor('#4a5578'))
c.setFont('Lato-Regular', 11.5)
c.drawCentredString(cx + CARD_W / 2, cy + CARD_H - 58, "Point your phone's camera at the code")

QR_SIZE = 226
module = QR_SIZE / n
qx = cx + (CARD_W - QR_SIZE) / 2
qy = cy + 80
# One path for all the dark modules, so no viewer draws seams between them.
path = c.beginPath()
for row, cells in enumerate(matrix):
    col = 0
    while col < n:
        if cells[col]:
            start = col
            while col < n and cells[col]:
                col += 1
            path.rect(qx + start * module, qy + (n - 1 - row) * module,
                      (col - start) * module, module)
        else:
            col += 1
c.setFillColor(NAVY)
c.drawPath(path, fill=1, stroke=0)
c.linkURL(URL, (qx, qy, qx + QR_SIZE, qy + QR_SIZE), relative=0)

c.setFillColor(HexColor('#1e3a8a'))
c.setFont('Lato-Bold', 15)
c.drawCentredString(cx + CARD_W / 2, cy + 34, SHOWN_URL)
c.linkURL(URL, (cx + 20, cy + 26, cx + CARD_W - 20, cy + 50), relative=0)

# Footer: the copy that needs no internet.
c.setFillColor(HexColor('#8c9cc8'))
c.setFont('Lato-Regular', 10.5)
c.drawString(LX, 30, "No internet? The station computer has its own copy: "
             "double-click Manual on its desktop.")

c.showPage()
c.save()
print('qr version', qr.version, 'modules', n, 'module pt', round(module, 2))
