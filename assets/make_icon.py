# ── Generátor ikony aplikace ────────────────────────────────────────────────
# Vykreslí 1024×1024 PNG ve stylu macOS Big Sur (zaoblený čtverec s okrajem):
# modrý gradient v barvách aplikace, bílý dokument s řádky a psacím kurzorem.
# Spuštění: .venv/bin/python assets/make_icon.py  → assets/icon_1024.png
# (potřebuje Pillow; z PNG pak iconutil vyrobí icon.icns)
from PIL import Image, ImageDraw, ImageFilter

S = 1024
MARGIN = 100          # standardní okraj ikon macOS
RADIUS = 232

ACCENT     = (79, 111, 255)    # #4f6fff
ACCENT_DIM = (42, 61, 153)     # #2a3d99
PAPER      = (242, 242, 247)   # #F2F2F7
LINE       = (142, 142, 147)   # #8E8E93

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

# gradientní pozadí (svisle ACCENT → ACCENT_DIM), maskované zaobleným čtvercem
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / S
    c = tuple(round(a + (b - a) * t) for a, b in zip(ACCENT, ACCENT_DIM))
    gd.line([(0, y), (S, y)], fill=c + (255,))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle(
    [MARGIN, MARGIN, S - MARGIN, S - MARGIN], RADIUS, fill=255)
img.paste(grad, (0, 0), mask)

# list papíru s ohnutým rohem vpravo nahoře — roh je opravdu odstřižený,
# takže za ním (i ve stínu) prosvítá modrý podklad
FOLD = 92
X0, Y0, X1, Y1 = 322, 242, 702, 762


def sheet(dx=0, dy=0):
    m = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(m)
    md.rounded_rectangle([X0 + dx, Y0 + dy, X1 + dx, Y1 + dy], 40, fill=255)
    md.polygon([(X1 - FOLD + dx, Y0 - 1 + dy), (X1 + 1 + dx, Y0 - 1 + dy),
                (X1 + 1 + dx, Y0 + FOLD + dy)], fill=0)
    return m


shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
shadow.paste((0, 0, 0, 90), (0, 0), sheet(10, 20))
img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18)))
img.paste(PAPER + (255,), (0, 0), sheet())

d = ImageDraw.Draw(img)
d.polygon([(X1 - FOLD, Y0), (X1 - FOLD, Y0 + FOLD), (X1, Y0 + FOLD)],
          fill=(205, 205, 212))

# řádky textu; poslední rozepsaný řádek s kurzorem v barvě ACCENT
x0 = 392
rows = [(612, 358), (612, 424), (612, 490), (612, 556)]
for x1, y in rows:
    d.rounded_rectangle([x0, y, x1, y + 26], 13, fill=LINE)
d.rounded_rectangle([x0, 622, 520, 648], 13, fill=ACCENT)
d.rounded_rectangle([540, 610, 566, 660], 8, fill=ACCENT)   # kurzor ▍

img.save("assets/icon_1024.png")
print("assets/icon_1024.png hotovo")
