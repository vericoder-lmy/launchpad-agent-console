# -*- coding: utf-8 -*-
"""画三家专属壁纸的总览图 walls_ai.png：每款 6 个时刻，按灯板上真实的亮度换算后显示。"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parent))
import wallpaper as wp  # noqa: E402

walls = [w for w in wp.WALLS if w[2] in wp.BRANDS and w[0] in wp.ROUND]
S, N = 20, 6
W, H = 150 + N * (8 * S + 18), len(walls) * (7 * S + 18) + 18
im = Image.new("RGB", (W, H), "#111")
d = ImageDraw.Draw(im)
font = ImageFont.truetype("msyh.ttc", 18)
at, high = next(h for h in wp._HOPS if h[1] == 2)
hop = [(at + s) / wp._LOOP for s in (-.9, .12, .33, .54, .9, 2)]         # 小人：挑跳起来的一段
for r, (wid, name, fam, fn, _) in enumerate(walls):
    y0 = 18 + r * (7 * S + 18)
    d.text((14, y0 + 40), fam, fill="#999", font=font)
    d.text((14, y0 + 66), name, fill="#fff", font=font)
    for k in range(N):
        x0 = 150 + k * (8 * S + 18)
        t = hop[k] if wid == "claude2" else k / N + .03
        for y in range(7):
            for x in range(8):
                c = wp.led(fn(x, y, t))[1:]
                c = tuple(int(255 * (v / 127) ** (1 / 1.8)) for v in c)
                d.rounded_rectangle((x0 + x * S, y0 + y * S, x0 + x * S + S - 3, y0 + y * S + S - 3), 3, fill=c)
im.save(OUT / "walls_ai.png")
print("已生成", OUT / "walls_ai.png")
