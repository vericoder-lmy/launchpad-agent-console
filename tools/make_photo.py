# -*- coding: utf-8 -*-
"""可选：想让设置网页显示真机照片，就把 Novation 官网的 Mini MK3 正面图做成底图 assets/photo.webp
有这个文件时网页优先用它，没有就用画的 launchpad.webp。
上半张 = 校正成正方形、所有灯都关掉的设备；下半张 = 透光蒙版（越白越透光）。
python tools/make_photo.py 官网图片.png
图片版权属于 Novation，只在自己电脑上用，不要公开（.gitignore 已经排除）。需要 Pillow 和 numpy。
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets"
SIZE = 1440
# 机身四角在 2400 图里的位置：左上、左下、右下、右上
QUAD = (199, 197, 188, 2208, 2210, 2208, 2201, 197)


def centers(gray):
    """量 8 列（行）彩色键的亮块中心，返回第一个键的中心和间距（占边长的比例）。"""
    def fit(profile, first):
        on = np.diff((profile > (profile.min() + profile.max()) / 2).astype(int), prepend=0, append=0)
        runs = [(x, y) for x, y in zip(np.where(on == 1)[0], np.where(on == -1)[0]) if y - x > .06 * SIZE]
        assert len(runs) == 8, runs
        pitch, start = np.polyfit(np.arange(first, first + 8), [(x + y) / 2 / SIZE for x, y in runs], 1)
        return start, pitch
    lo, hi = int(.15 * SIZE), int(.84 * SIZE)
    return fit(gray[lo:, :hi].mean(0), 0), fit(np.pad(gray[lo:, :hi].mean(1), (lo, 0), constant_values=40), 1)


def main(src):
    im = Image.open(src).convert("RGBA")
    bg = Image.new("RGBA", im.size, (20, 20, 24, 255))
    bg.alpha_composite(im)
    im = bg.convert("RGB").transform((SIZE, SIZE), Image.QUAD, QUAD, Image.BICUBIC)
    (x0, px), (y0, py) = centers(np.asarray(im.convert("L"), float))
    print(f"起点 {x0:.4f},{y0:.4f} 间距 {px:.4f},{py:.4f}")
    half = int(.0485 * SIZE)

    def box(r, c):
        cx, cy = round((x0 + c * px) * SIZE), round((y0 + r * py) * SIZE)
        return cx - half, cy - half, cx + half, cy + half

    # 官网图里本来就没亮的键
    grey = [(1, 2), (1, 5), (2, 2), (4, 7), (5, 5), (6, 7), (7, 4), (8, 2)]
    tiles = {k: im.crop(box(*k)) for k in grey}
    notch = im.crop(box(4, 4))              # 中间四个键各缺一个角，这个缺左下角
    soft = Image.new("L", (half * 2, half * 2), 0)
    soft.paste(255, (3, 3, half * 2 - 3, half * 2 - 3))
    soft = soft.filter(ImageFilter.GaussianBlur(1.5))
    out = im.copy()
    for r in range(1, 9):
        for c in range(8):
            if (r, c) in tiles or (r, c) == (4, 4):
                continue
            if r in (4, 5) and c in (3, 4):
                t = notch
                if c == 3:
                    t = t.transpose(Image.FLIP_LEFT_RIGHT)
                if r == 5:
                    t = t.transpose(Image.FLIP_TOP_BOTTOM)
            else:
                t = tiles[min(grey, key=lambda k: (k[0] - r) ** 2 + (k[1] - c) ** 2)]
            out.paste(t, box(r, c)[:2], soft)

    lum = np.asarray(out.convert("L"), float)
    mask = np.zeros_like(lum)
    for r in range(9):
        for c in range(9):
            x, y, x2, y2 = box(r, c)
            if r == 0 or c == 8:            # 深色键：只有字和边框透光
                x, y, x2, y2 = x + 6, y + 6, x2 - 6, y2 - 6
            lo, hi = (90, 220) if (r, c) == (0, 8) else (80, 185) if r == 0 or c == 8 else (62, 140)
            mask[y:y2, x:x2] = np.clip((lum[y:y2, x:x2] - lo) / (hi - lo), 0, 1) * 255
    both = Image.new("RGB", (SIZE, SIZE * 2))
    both.paste(out, (0, 0))
    both.paste(Image.fromarray(mask.astype("uint8")).convert("RGB"), (0, SIZE))
    OUT.mkdir(exist_ok=True)
    both.save(OUT / "photo.webp", quality=90, method=6)
    print("已生成", OUT / "photo.webp", (OUT / "photo.webp").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1])
