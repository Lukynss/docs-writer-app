# ── Generátor ikony aplikace ────────────────────────────────────────────────
# Vykreslí 1024×1024 PNG ve stylu macOS Big Sur (zaoblený čtverec s okrajem):
# modrý gradient v barvách aplikace, bílý dokument s řádky a psacím kurzorem.
# Spuštění: .venv/bin/python assets/make_icon.py  → assets/icon_1024.png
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

# měkký stín pod dokumentem
shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(shadow).rounded_rectangle(
    [332, 262, 712, 782], 40, fill=(0, 0, 0, 90))
img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18)))

d = ImageDraw.Draw(img)

# list papíru s ohnutým rohem vpravo nahoře
FOLD = 92
d.rounded_rectangle([322, 242, 702, 762], 40, fill=PAPER)
d.polygon([(702 - FOLD, 242), (702, 242), (702, 242 + FOLD)],
          fill=tuple(round(c * 0.82) for c in PAPER))
d.polygon([(702 - FOLD, 242), (702 - FOLD, 242 + FOLD), (702, 242 + FOLD)],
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
