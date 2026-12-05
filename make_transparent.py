"""
Turns frames with a white background into transparent PNGs.

  1. put your 5 originals in a folder called  leagues_raw/  (names: carbonite.png, bronzium.png, ...)
  2. pip install pillow
  3. python make_transparent.py       -> writes leagues/carbonite.png etc.

It removes the white outside the frame AND the white window in the middle (it floods from the corners
and from the centre), so white highlights inside the frame itself are kept.
"""
import os
import sys

from PIL import Image, ImageDraw

SRC, DST, TOL = "leagues_raw", "leagues", 28   # raise TOL (e.g. 45) if white fringes remain

os.makedirs(DST, exist_ok=True)
files = [f for f in os.listdir(SRC)] if os.path.isdir(SRC) else []
if not files:
    sys.exit(f"Put your images in the '{SRC}' folder first.")
for name in files:
    if not name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        continue
    im = Image.open(os.path.join(SRC, name)).convert("RGBA")
    w, h = im.size
    for pt in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, h // 2)]:
        px = im.getpixel(pt)
        if min(px[:3]) > 215 and px[3] > 0:                       # only flood where it really is white
            ImageDraw.floodfill(im, pt, (255, 255, 255, 0), thresh=TOL)
    out = os.path.join(DST, os.path.splitext(name)[0].lower() + ".png")
    im.save(out)
    print("wrote", out)
