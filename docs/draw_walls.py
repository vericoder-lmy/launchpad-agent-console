# -*- coding: utf-8 -*-
"""画壁纸总览 walls.png，每种 3 个时刻。"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent
sys.path.insert(0, str(OUT.parent))
import wallpaper as wp  # noqa: E402


def font(size, bold=True):
    return ImageFont.truetype(r"C:\Windows\Fonts\msyh%s.ttc" % ("bd" if bold else ""), size)


def board(d, x, y, fn, t, s, g):
    d.rounded_rectangle((x, y, x + 8 * s + 11, y + 7 * s + 11), 8, fill="#161618")
    for j in range(7):
        for i in range(8):
            c = tuple(max(0, min(255, int(v))) for v in fn(i, j, t))
            d.rounded_rectangle((x + 7 + i * s, y + 7 + j * s, x + 7 + i * s + s - g, y + 7 + j * s + s - g), 3, fill=c)


s, cols = 17, 3
bw, bh = 8 * s + 12, 7 * s + 12
cw, ch = bw * 3 + 34, bh + 54
rows = -(-len(wp.WALLS) // cols)
im = Image.new("RGB", (40 + cols * cw, 30 + rows * ch), "#f4f1ea")
d = ImageDraw.Draw(im)
for n, (_, name, fam, fn, _) in enumerate(wp.WALLS):
    x, y = 30 + n % cols * cw, 24 + n // cols * ch
    d.text((x, y), f"{name}", font=font(20), fill="#23211e")
    d.text((x + bw * 3 + 6, y + 4), fam, font=font(15, False), fill="#6d685f", anchor="ra")
    for k in range(3):
        board(d, x + k * (bw + 3), y + 32, fn, .08 + k * .27, s, 2)
im.save(OUT / "walls.png")
