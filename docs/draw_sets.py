# -*- coding: utf-8 -*-
"""画三家配套的状态壁纸：walls_sets.png 每款 2 个时刻；加参数 gif 时再出动图 walls_sets.gif。"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parent))
import wallpaper as wp  # noqa: E402

COLS = [("idle", "平时"), *wp.WHEN.items()]
NAME = {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"}
font = lambda n: ImageFont.truetype("msyh.ttc", n)
AT = {"codex_ok": (.3, .6), "codex_fail": (.1, .4), "claude2": (.02, .0514), "claude_ok": (.05, .13), "claude_ask": (.03, .1),
      "anti_ok": (.08, .5), "anti_ask": (.08, .4)}


def board(d, x0, y0, lights, S):
    for n, c in lights.items():
        x, y = n % 10 - 1, 7 - n // 10
        d.rounded_rectangle((x0 + x * S, y0 + y * S, x0 + x * S + S - 3, y0 + y * S + S - 3), 3,
                            fill=tuple(int(255 * (min(127, max(0, v)) / 127) ** (1 / 1.8)) for v in c[1:]))


S, G = 14, 12
W = 130 + 5 * (2 * 8 * S + G + 26)
im = Image.new("RGB", (W, 44 + 3 * (7 * S + 44)), "#161616")
d = ImageDraw.Draw(im)
for c, (key, text) in enumerate(COLS):
    d.text((130 + c * (16 * S + G + 26), 12), text, font=font(17), fill="#ddd")
for r, (app, walls) in enumerate(wp.SETS.items()):
    y0 = 48 + r * (7 * S + 44)
    d.text((14, y0 + 38), NAME[app], font=font(17), fill="#fff")
    for c, (key, _) in enumerate(COLS):
        x0 = 130 + c * (16 * S + G + 26)
        if key not in walls:
            d.text((x0, y0 + 40), "这个软件看不出来", font=font(14), fill="#777")
            continue
        w = wp.BY_ID[walls[key]]
        for k, t in enumerate(AT.get(w[0], (.05, .55))):
            board(d, x0 + k * (8 * S + G), y0, wp.render(w[0], t * w[4], 1), S)
        d.text((x0, y0 + 7 * S + 4), w[1], font=font(14), fill="#999")
im.save(OUT / "walls_sets.png")
for walls in wp.SETS.values():
    for w in map(wp.BY_ID.get, walls.values()):
        lit = [[max(c[1:]) for c in wp.render(w[0], w[4] * k / 300, 1).values() if any(c[1:])] for k in range(300)]
        print(w[0], w[1], "最暗一格", min(map(min, lit)), "亮的格子", min(map(len, lit)), "~", max(map(len, lit)))
if "gif" in sys.argv:
    S, frames = 17, []
    for k in range(240):
        i = Image.new("RGB", (120 + 5 * (8 * S + 20), 40 + 3 * (7 * S + 26)), "#161616")
        d = ImageDraw.Draw(i)
        for c, (key, text) in enumerate(COLS):
            d.text((120 + c * (8 * S + 20), 10), text, font=font(16), fill="#ddd")
            for r, (app, walls) in enumerate(wp.SETS.items()):
                if key in walls:
                    board(d, 120 + c * (8 * S + 20), 40 + r * (7 * S + 26), wp.render(walls[key], k / 20 * 1.5, 1), S)
        for r, app in enumerate(wp.SETS):
            d.text((10, 40 + r * (7 * S + 26) + 48), NAME[app], font=font(16), fill="#fff")
        frames.append(i.quantize(200, dither=Image.Dither.NONE))
    frames[0].save(OUT / "walls_sets.gif", save_all=True, append_images=frames[1:], duration=50, loop=0)
