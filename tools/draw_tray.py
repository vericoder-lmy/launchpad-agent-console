# -*- coding: utf-8 -*-
"""画托盘图标 assets/tray.ico（紫色）和 tray_off.ico（没连上灯板时的灰色）。需要 Pillow，只有改图标时才要运行。"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets"
SIZES = (16, 20, 24, 28, 32, 40, 48, 64, 128, 256)


def draw(n, on):
    """3 x 3 个按键，左上亮、右下深，中间一个是白的。先画大再缩小，边缘才圆滑。"""
    k = 8
    im = Image.new("RGBA", (n * k, n * k))
    d = ImageDraw.Draw(im)
    gap = max(1, round(n / 16))
    pad = (n - 2 * gap) // 3
    edge = (n - 3 * pad - 2 * gap) // 2
    for y in range(3):
        for x in range(3):
            v = (x + y) / 4
            a, b = ((206, 160, 255), (116, 44, 255)) if on else ((176, 176, 182), (112, 112, 120))
            color = tuple(round(p + (q - p) * v) for p, q in zip(a, b))
            if x == y == 1:
                color = (255, 255, 255) if on else (214, 214, 218)
            x0, y0 = (edge + x * (pad + gap)) * k, (edge + y * (pad + gap)) * k
            d.rounded_rectangle((x0, y0, x0 + pad * k - 1, y0 + pad * k - 1), pad * k * .24, fill=(*color, 255))
    return im.resize((n, n), Image.LANCZOS)


for name, on in (("tray.ico", True), ("tray_off.ico", False)):
    ims = [draw(n, on) for n in SIZES]
    ims[-1].save(OUT / name, sizes=[(n, n) for n in SIZES], append_images=ims[:-1], bitmap_format="bmp")
    print("已生成", OUT / name)
