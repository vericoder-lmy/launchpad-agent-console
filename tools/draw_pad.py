# -*- coding: utf-8 -*-
"""画一张设备正面图，给设置网页当底图：assets/launchpad.webp
上半张 = 所有灯都关掉的设备；下半张 = 透光蒙版（越白越透光）。全部是代码画的，没有用任何照片。
python tools/draw_pad.py        需要 Pillow 和 numpy
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets" / "launchpad.webp"
SIZE, K = 1440, 2                               # 放大 2 倍画，再缩小，边缘才平滑
N = SIZE * K
X0, Y0, PITCH, HALF = .0990, .0969, .1001, .0420    # 和 web/lights.js 里的 GRID 一致
CUT = {(4, 3): (1, 1), (4, 4): (0, 1), (5, 3): (1, 0), (5, 4): (0, 0)}     # 中间四个键朝中心各缺一个角


def blur(im, r):
    return im.filter(ImageFilter.GaussianBlur(r * K))


def shape(r, c, grow=0.0, radius=5):
    """一个键的外形，画在整张图大小的灰度图上。"""
    im = Image.new("L", (N, N), 0)
    d = ImageDraw.Draw(im)
    x, y, h = (X0 + c * PITCH) * N, (Y0 + r * PITCH) * N, HALF * N + grow * K
    d.rounded_rectangle((x - h, y - h, x + h, y + h), radius * K, fill=255)
    if (r, c) in CUT:
        sx, sy = ((1 if v else -1) for v in CUT[r, c])
        s = 22 * K + grow * K * .6
        ax, ay = x + sx * h, y + sy * h
        d.polygon([(ax + sx, ay + sy), (ax - sx * s, ay + sy), (ax + sx, ay - sy * s)], fill=0)
    return im


def glyph(d, r, c, fill):
    x, y, s = (X0 + c * PITCH) * N, (Y0 + r * PITCH) * N, 14 * K
    if (r, c) == (0, 8):                        # 右上角的标志灯
        d.rounded_rectangle((x - 3 * s, y - 3 * s, x + 3 * s, y + 3 * s), 8 * K, fill=fill)
        return
    if r == 0 and c < 4:
        pts = {0: ((-1, .8), (1, .8), (0, -.9)), 1: ((-1, -.8), (1, -.8), (0, .9)),
               2: ((.8, -1), (.8, 1), (-.9, 0)), 3: ((-.8, -1), (-.8, 1), (.9, 0))}[c]
        d.polygon([(x + a * s, y + b * s) for a, b in pts], fill=fill)
    elif r == 0:                                # 其余的顶部键：圆环、方框、横条、圆点
        w = 5 * K
        if c == 4:
            d.ellipse((x - s, y - s, x + s, y + s), outline=fill, width=w)
        elif c == 5:
            d.rounded_rectangle((x - s, y - s, x + s, y + s), 3 * K, outline=fill, width=w)
        elif c == 6:
            for k in (-1, 0, 1):
                d.rectangle((x - s, y + k * .75 * s - w / 2, x + s, y + k * .75 * s + w / 2), fill=fill)
        else:
            d.ellipse((x - .62 * s, y - .62 * s, x + .62 * s, y + .62 * s), fill=fill)
    elif r == 8:                                # 右下角：停止
        d.rounded_rectangle((x - .9 * s, y - .9 * s, x + .9 * s, y + .9 * s), 3 * K, fill=fill)
    else:
        d.line([(x - .55 * s, y - s), (x + .6 * s, y), (x - .55 * s, y + s)], fill=fill, width=int(4.5 * K), joint="curve")


def main():
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:N, 0:N] / N
    # 机身：深灰，左上稍亮，加一点磨砂颗粒
    grain = np.asarray(Image.fromarray((rng.random((SIZE, SIZE)) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(.8)).resize((N, N)), float) / 255 - .5
    base = 50 - 17 * (xx * .55 + yy * .75) + grain * 16
    pic = np.stack([base * 1.0, base * 1.0, base * 1.09], -1)
    edge = np.minimum.reduce([xx, yy, 1 - xx, 1 - yy]) * SIZE
    pic *= (1 + .35 * np.exp(-((edge - 5) / 3) ** 2) - .5 * np.exp(-edge / 2.5))[..., None]
    mask = np.zeros((N, N))
    # 键的缝隙和影子
    well = Image.new("L", (N, N), 0)
    for r in range(9):
        for c in range(9):
            well.paste(255, (0, 0), shape(r, c, 4, 8))
    pic *= (1 - .62 * np.asarray(blur(well, 3.5), float) / 255)[..., None]
    for r in range(9):
        for c in range(9):
            a = shape(r, c)
            box = a.getbbox()
            x, y, x2, y2 = box[0] - 8, box[1] - 8, box[2] + 8, box[3] + 8
            cut = lambda im: np.asarray(im.crop((x, y, x2, y2)), float) / 255
            al, inner = cut(a), cut(shape(r, c, -5, 4))
            v, u = np.mgrid[0:y2 - y, 0:x2 - x] / (x2 - x) - .5
            if r and c < 8:                     # 硅胶键：中间亮一点，四边圆下去
                lit = 178 + 14 * np.exp(-(u * u + v * v) * 9) - 10 * (u + v) + rng.uniform(-5, 5)
                lit = lit * (.80 + .20 * cut(blur(shape(r, c, -7, 4), 3)))
                rgb = np.stack([lit, lit, lit * .995], -1)
                m = cut(blur(shape(r, c, -1), .8))
            else:                               # 深色键：只有符号和边框透光
                sym = Image.new("L", (N, N), 0)
                glyph(ImageDraw.Draw(sym), r, c, 255)
                s = cut(blur(sym, .5))
                ring = np.clip(al - inner, 0, 1) if (r, c) != (0, 8) else 0 * al
                lit = 27 + 6 * (.5 - v) + 88 * ring * (1.05 - .3 * (u + v)) + 190 * s
                rgb = np.stack([lit, lit, lit * 1.10], -1)
                m = np.clip(s + ring * .55, 0, 1)
            old = pic[y:y2, x:x2]
            pic[y:y2, x:x2] = old + (rgb - old) * al[..., None]
            mask[y:y2, x:x2] = np.maximum(mask[y:y2, x:x2], m * 255)
    small = lambda arr: Image.fromarray(np.clip(arr, 0, 255).astype("uint8")).resize((SIZE, SIZE), Image.LANCZOS)
    both = Image.new("RGB", (SIZE, SIZE * 2))
    both.paste(small(pic).convert("RGB"), (0, 0))
    both.paste(small(mask).convert("RGB"), (0, SIZE))
    OUT.parent.mkdir(exist_ok=True)
    both.save(OUT, quality=88, method=6)
    print("已生成", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
