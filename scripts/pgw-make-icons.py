"""Generuje ikony aplikacji (PWA, favicon, wersja desktop) do assets/icons/.

Użycie: python scripts/pgw-make-icons.py   (wymaga Pillow)
Motyw: czerwone tło TOYA, białe koło zębate (serwis) i litera T.
"""
import math, os, sys
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "icons")
RED, WHITE = (215, 25, 32, 255), (255, 255, 255, 255)
FONTS = ["C:/Windows/Fonts/arialbd.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font(size):
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def draw_icon(size, maskable=False):
    s = size * 4  # rysujemy w 4x i zmniejszamy (gładkie krawędzie)
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if maskable:
        d.rectangle([0, 0, s, s], fill=RED)
        scale = 0.62
    else:
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=RED)
        scale = 0.80
    cx = cy = s / 2
    R = s * scale / 2          # promień zewnętrzny zębów
    r_body = R * 0.80          # korpus koła
    teeth = 8
    pts = []
    for i in range(teeth * 4):
        a = (i / (teeth * 4)) * 2 * math.pi - math.pi / 2
        rad = R if (i % 4) in (1, 2) else r_body
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    d.polygon(pts, fill=WHITE)
    d.ellipse([cx - r_body, cy - r_body, cx + r_body, cy + r_body], fill=WHITE)
    r_in = R * 0.62
    d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=RED)
    f = font(int(r_in * 1.35))
    d.text((cx, cy + r_in * 0.04), "T", font=f, fill=WHITE, anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    for n in (32, 180, 192, 512, 1024):
        draw_icon(n).save(os.path.join(OUT, f"icon-{n}.png"))
    for n in (192, 512):
        draw_icon(n, maskable=True).save(os.path.join(OUT, f"icon-maskable-{n}.png"))
    draw_icon(256).save(os.path.join(OUT, "favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    print("ikony zapisane w", OUT)


if __name__ == "__main__":
    sys.exit(main())
