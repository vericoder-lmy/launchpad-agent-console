# -*- coding: utf-8 -*-
"""动态壁纸：8 列 x 7 行（y=0 在最上）。每种壁纸是函数 f(x, y, t)，t 在 0~1 循环，
返回 0~255 的 RGB。时间只乘整数倍，保证首尾无缝。加新壁纸：写函数，加进 WALLS。
"""
import colorsys
import json
import math
import os
import random

from keymap import retry

TAU = math.tau
sin, cos = math.sin, math.cos
_rnd = random.Random(7)


def mix(a, b, k):
    k = max(0, min(1, k))
    return tuple(p + (q - p) * k for p, q in zip(a, b))


def ramp(*hexes):
    """颜色渐变：ramp('#..', ...)(0~1) -> RGB。"""
    stops = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in hexes]

    def at(v):
        v = max(0, min(.9999, v)) * (len(stops) - 1)
        i = int(v)
        return mix(stops[i], stops[i + 1], v - i)
    return at


def loop(*hexes):
    """首尾相接的渐变。"""
    r = ramp(*hexes, hexes[0])
    return lambda v: r(v % 1)


def flow(x, y, t, s=1.0):
    """像云一样缓慢翻涌，0~1。"""
    a = sin(x * .8 * s + 1.8 * sin(y * .55 + TAU * t))
    b = sin(y * 1.0 * s - TAU * t + 1.5 * sin(x * .5 - TAU * t))
    c = sin((x + y) * .45 * s + TAU * 2 * t)
    return .5 + (a + b + .7 * c) / 5.4


_CELL = [[(_rnd.random(), _rnd.choice((1, 1, 2, 2, 3)), _rnd.random()) for _ in range(8)] for _ in range(7)]


def twinkle(x, y, t, sharp=8):
    phase, speed, _ = _CELL[y][x]
    return max(0, sin(TAU * (speed * t + phase))) ** sharp


_COLS = [(_rnd.random(), _rnd.choice((1, 2, 2, 3))) for _ in range(8)]


def fall(x, y, t, tail=5.0, span=12):
    """每列有光点落下：返回 (是否为头部, 尾巴亮度 0~1)。"""
    off, speed = _COLS[x]
    head, glow = False, 0
    for shift in (0, .5):
        d = (t * speed + off + shift) % 1 * span * 1.3 - y
        head = head or 0 <= d < 1
        glow = max(glow, 1 - d / tail if d >= 1 else 0)
    return head, glow


def tongue(x, y, t):
    """火苗：0 是空处，1 是火心。"""
    lick = sin(x * 1.9 + TAU * 3 * t) + sin(x * .8 - TAU * 2 * t + 1) + sin(y * 1.4 + x * 1.1 + TAU * 5 * t)
    return y / 6 * .95 - .12 + lick * .13


def _spots(n, seed):
    r = random.Random(seed)
    return [(r.uniform(0, 7), r.random(), r.choice((1, 2)), r.random()) for _ in range(n)]


# ---- 紫 ----
# 灯珠的蓝光很抢眼，伽马校正又会把红压得更暗，屏幕上的深紫到灯板上会变蓝。
# 所以紫色系的红有下限（少了偏蓝）也有上限（多了偏粉，越接近白色放得越宽）。
# 用户喜欢呼吸渐变：purple() 统一加一层呼吸（紫焰除外，它和橙色火焰一致）。暗的、不亮的像素可以有。
RED = .52


def purple(fn, period, depth=.32):
    beats = max(1, round(period / 5))       # 约 5 秒呼吸一次，循环内整数次

    def f(x, y, t):
        k = 1 - depth * (.5 + .5 * sin(TAU * beats * t - (x + y) * .28))
        r, g, b = fn(x, y, t)
        r, g, b = r * k ** 1.4, g * k ** 1.9, b * k ** .8          # 变暗时更浓；三色一起压暗会发灰
        return max(min(r, b * .78 + g * .25), b * RED ** (1 / 1.8)), g, b
    return f


_haze = ramp("#150420", "#420e5e", "#8220b8", "#ae48f0", "#e4c4ff")
_neon = loop("#3a0c54", "#7a1cb0", "#a838f0", "#c890ff", "#9430dc", "#50127a")
_gem = ramp("#1c0628", "#521478", "#a040ec", "#ecdcff")
_lav = ramp("#2e0e42", "#7032a4", "#a866ec", "#e6d0ff")
_flame = ramp("#08020c", "#3c0c5a", "#8a22cc", "#b454ff", "#ead2ff")
_breath = ramp("#1e0830", "#561680", "#9430dc", "#ba70ff", "#e4ccff")


def breathe(x, y, t):
    wave = .5 + .5 * sin(TAU * 2 * t - math.hypot(x - 3.5, y - 3) * .32)
    slope = .5 + .5 * sin(TAU * t + x * .45 - y * .3)
    return _breath(.05 + .6 * wave + .3 * slope)


def flame(x, y, t):
    return _flame(tongue(x, y, t))


def haze(x, y, t):
    return _haze(flow(x, y, t) ** 1.25)


def neon(x, y, t):
    v = (x + y * .8) / 13 - t
    edge = max(0, 1 - abs((v * 2) % 1 - .5) * 9)
    return mix(_neon(v), (232, 216, 255), edge * .55)


def gem(x, y, t):
    return _gem(.12 + .2 * flow(x, y, t) + .75 * twinkle(x, y, t))


def wisteria(x, y, t):
    head, tail = fall(x, y, t, 5.5)
    return (232, 212, 255) if head else mix((20, 5, 28), (160, 52, 230), tail ** 1.4)


def lavender(x, y, t):
    crest = 3 + 1.5 * sin(x * .75 + TAU * t) + .8 * sin(x * .4 - TAU * 2 * t)
    d = y - crest
    return _lav(max(0, 1 - abs(d) / 1.5) * .75 + (.24 - .02 * d if d > 0 else .05))


def bloom(x, y, t):
    dx, dy = x - 3.5, y - 3
    d, a = math.hypot(dx, dy), math.atan2(dy, dx)
    size = 3.5 + .7 * sin(TAU * t)
    petal = size * (.66 + .34 * cos(4 * a + TAU * t))
    if d < .8:
        return 240, 224, 255
    return _haze(.95 - d / petal * .5 if d < petal else .2 - .04 * d)


def pulse(x, y, t):
    d = math.hypot(x - 3.5, y - 3)
    v = (.5 + .5 * cos(d * 1.5 - TAU * 2 * t)) ** 2
    return mix((21, 5, 30), mix((186, 84, 255), (136, 32, 200), d / 4.6), v)


# ---- 蓝青 ----
_sea = ramp("#020a1c", "#06285c", "#0c5aa8", "#24a8dc", "#c4f6ff")
_DROPS = [(_rnd.uniform(0, 7), _rnd.uniform(0, 6), i / 5, colorsys.hsv_to_rgb(h, .75, 1))
          for i, h in enumerate((.52, .6, .78, .47, .68))]


def aurora(x, y, t):
    a = sin(TAU * t + x * .7 + y * .35) + sin(TAU * t * 2 - x * .4 + y * .8)
    hue = .52 + .17 * sin(TAU * t + x * .3 - y * .25)
    return tuple(c * 255 for c in colorsys.hsv_to_rgb(hue, .85, .16 + .17 * (a + 2)))


_vsea = ramp("#0a0214", "#3c0e60", "#7c24b8", "#b264f6", "#ecdcff")
_VIOLET = [(*d[:3], c) for d, c in zip(_DROPS, ((.68, .26, 1), (.6, .14, .9), (.72, .4, 1), (.64, .18, .96), (.7, .32, 1)))]


def ripple(x, y, t, drops=_DROPS, base=(10, 12, 26), top=255):
    out = list(base)
    for cx, cy, t0, color in drops:
        age = (t - t0) % 1
        v = max(0, 1 - abs(math.hypot(x - cx, y - cy) - age * 11) / 1.3) * (1 - age) ** 1.2
        for i in range(3):
            out[i] += color[i] * 255 * v
    return tuple(min(top, c) for c in out)


def violet_ripple(x, y, t):
    c = [14, 4, 20]
    for i, v in enumerate(ripple(x, y, t, _VIOLET, (0, 0, 0), 9999)):
        c[i] += v * 1.15
    top = max(1, max(c) / 255)              # 叠加过亮时整体缩小，直接截断会变粉
    return tuple(v / top for v in c)


def violet_aurora(x, y, t):
    """和极光同样的流动，颜色在深紫和淡紫之间变。"""
    a = sin(TAU * t + x * .7 + y * .35) + sin(TAU * t * 2 - x * .4 + y * .8)
    hue = .5 + .5 * sin(TAU * t + x * .3 - y * .25)
    v = .06 + .235 * (a + 2)
    return tuple(c * v for c in mix((140, 18, 216), (178, 78, 255), hue))


def violet_sea(x, y, t):
    return sea(x, y, t, _vsea)


def sea(x, y, t, pal=None):
    a = abs(sin(x * .9 + 1.3 * sin(y * .8 + TAU * t)) + sin(y * 1.1 - x * .4 - TAU * t))
    return (pal or _sea)((1 - a / 2) ** 2 * (1.05 - y * .07) + .08)


# ---- 粉 ----
_peach = ramp("#300a1c", "#8c1c50", "#f0568c", "#ffa88c", "#ffe4d0")
_PETALS = _spots(9, 21)


def sakura(x, y, t):
    v = 0
    for x0, off, speed, ph in _PETALS:
        k = (t * speed + off) % 1
        px, py = x0 + 1.3 * sin(TAU * (k + ph)), k * 9.5 - 1.5
        v += math.exp(-((x - px) ** 2 + (y - py) ** 2) * 1.7)
    return mix(mix((40, 10, 26), (84, 22, 52), y / 6), (255, 172, 208), v)


def peach(x, y, t):
    return _peach(flow(x, y, t, .8) ** 1.2)


# ---- 红橙 ----
_fire = ramp("#0c0202", "#5c0a02", "#d43404", "#ff8c10", "#ffe27a")
_dusk = ramp("#1c0a3c", "#5a1660", "#c02c50", "#ff6a28", "#ffb040")


def fire(x, y, t):
    return _fire(tongue(x, y, t))


def dusk(x, y, t):
    sun = math.hypot(x - 3.5, (y - 3.2 - .5 * sin(TAU * t)) * 1.05)
    sky = _dusk(y / 5 + .05 * sin(TAU * t + x * .6))
    if y >= 5:
        glint = max(0, 1 - abs(x - 3.5) / 3) * (.5 + .5 * sin(TAU * 3 * t + x * 2.1 + y * 3))
        return mix((46, 12, 60), (255, 170, 70), glint)
    return mix(sky, (255, 226, 130), 1.9 - sun)


# ---- 金 ----
_gold = ramp("#1c0e02", "#6a3c04", "#c88410", "#ffcc48", "#fff4cc")


def gold(x, y, t):
    band = ((x + y * .6) / 11 - t * 2) % 1
    return _gold(.2 + .12 * flow(x, y, t) + .75 * max(0, 1 - abs(band - .5) * 5) ** 1.5)


def dune(x, y, t):
    return _gold(.12 + .7 * (.5 + .5 * sin(y * 1.5 + 1.4 * sin(x * .6 + TAU * t) - TAU * t)) ** 1.6)


# ---- 绿 ----
_FLIES = [(_rnd.random(), _rnd.random(), _rnd.choice((1, 2)), _rnd.choice((1, 2)), _rnd.random()) for _ in range(7)]


def rain(x, y, t):
    head, tail = fall(x, y, t)
    return (190, 255, 205) if head else mix((4, 14, 8), (20, 190, 80), tail)


def firefly(x, y, t):
    v = 0
    for a, b, i, j, ph in _FLIES:
        px, py = 3.5 + 3.5 * sin(TAU * (i * t + a)), 3 + 3 * sin(TAU * (j * t + b))
        v += math.exp(-((x - px) ** 2 + (y - py) ** 2) * 1.1) * (.35 + .65 * (.5 + .5 * sin(TAU * (3 * t + ph))))
    return mix(mix((4, 22, 14), (10, 44, 20), y / 6), (212, 255, 90), v)


# ---- 多彩 ----
def night(x, y, t):
    c = mix(mix((8, 8, 34), (30, 16, 70), y / 6), (226, 232, 255), twinkle(x, y, t, 14) * _CELL[y][x][2])
    m = (t * 3) % 3                 # 每轮划过一次流星
    if m < 1:
        head = m * 14 - 2
        along, off = (x + y) / 2 * 1.4, abs(x - y - 1)
        if off < 1 and 0 <= head - along < 3.5:
            c = mix(c, (255, 255, 255), 1 - (head - along) / 3.5)
    return c


def rainbow(x, y, t):
    return tuple(c * 255 for c in colorsys.hsv_to_rgb(((x + y * .7) / 13 - t) % 1, .82, .78))


# ---- 三家 AI 的专属壁纸：标志、配色和大家熟悉的画面。主体每一格都够亮，主体之外完全不亮 ----
BRANDS = ("Codex", "Claude", "Antigravity")
BLACK, WHITE = (0, 0, 0), (255, 255, 255)
_FOUR = ((49, 134, 255), (0, 205, 105), (255, 214, 40), (252, 65, 61))
_quad = loop("#3186ff", "#00b95c", "#ffe432", "#fc413d", "#a05cf0")
_blue = loop("#9a86ff", "#4a52ff", "#2f7cff", "#6a5cff")
_ember = ramp("#cc3a08", "#e8500c", "#ff8a18", "#ffc23c", "#ffec9c")
_coral = ramp("#e04a16", "#f8743a", "#ffa566", "#fff0dc")


def vivid(c):
    """两种颜色混合处容易发暗，补到足够亮。"""
    return tuple(v * max(1, 205 / max(c)) for v in c)


def pixel(rows, x, y):
    """像素画里这一格的记号，画外面算 '.'。"""
    return rows[y][x] if 0 <= y < len(rows) and 0 <= x < len(rows[y]) else "."


# 4 x 7 的字母
_ABC = {
    "A": (".##.", "#..#", "#..#", "####", "#..#", "#..#", "#..#"), "C": (".###", "#...", "#...", "#...", "#...", "#...", ".###"),
    "D": ("###.", "#..#", "#..#", "#..#", "#..#", "#..#", "###."), "E": ("####", "#...", "#...", "###.", "#...", "#...", "####"),
    "G": (".###", "#...", "#...", "#.##", "#..#", "#..#", ".###"), "I": ("##", "##", "##", "##", "##", "##", "##"),
    "L": ("#...", "#...", "#...", "#...", "#...", "#...", "####"), "N": ("#..#", "##.#", "##.#", "#.##", "#.##", "#..#", "#..#"),
    "O": (".##.", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."), "R": ("###.", "#..#", "#..#", "###.", "##..", "#.#.", "#..#"),
    "T": ("####", ".##.", ".##.", ".##.", ".##.", ".##.", ".##."), "U": ("#..#", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."),
    "V": ("#..#", "#..#", "#..#", "#..#", "#..#", ".##.", ".##."), "X": ("#..#", "#..#", ".##.", ".##.", ".##.", "#..#", "#..#"),
    "Y": ("#..#", "#..#", "#..#", ".##.", ".##.", ".##.", ".##.")}


def title(word, color):
    """名字从右往左滚过去，字有整块灯板那么高。color(第几列 0~1, y, t) -> 颜色。"""
    rows = ["".join(_ABC[c][y] + "." for c in word) for y in range(7)]
    wide = len(rows[0])

    def f(x, y, t):
        c = x + int(t * (wide + 8)) - 8
        return color(c / wide, y, t) if pixel(rows, c, y) == "#" else BLACK
    return f


# Claude
_STAR = ("#..##..#", ".#.##.#.", "..####..", "########", "..####..", ".#.##.#.", "#..##..#")


def claude_star(x, y, t):
    """标志的放射形：一圈圈亮光从中心沿着每一道往外走。"""
    if _STAR[y][x] != "#":
        return BLACK
    return _coral(.42 + .42 * sin(TAU * 4 * t - math.hypot(x - 3.5, y - 3) * 1.3))


def star(x, y, t):
    """光芒绕着中心转，一收一放。"""
    d, a = math.hypot(x - 3.5, y - 3), math.atan2(y - 3, x - 3.5)
    beat = .5 + .5 * sin(TAU * 2 * t)
    v = max(0, 1.3 - d / (2.8 + 1.7 * beat)) * (.35 + .65 * (.5 + .5 * cos(8 * a + TAU * 2 * t)))
    if d < .8:
        return 255, 240, 214
    return _coral((v - .3) * 1.5) if v > .3 else BLACK


_THINK = (("", "", "", "...##..."),
          ("", "", "...##...", "..####..", "...##..."),
          ("", "...##...", "...##...", ".######.", "...##...", "...##..."),
          ("", ".#.##.#.", "..####..", ".######.", "..####..", ".#.##.#."),
          _STAR)


def claude_think(x, y, t):
    """Claude 思考时那个会变的小星号：点、十字、星、整朵绽开，再收回去。"""
    u = t * 4 % 1 * 8
    n = int(u) if u < 5 else 8 - int(u)             # 0 1 2 3 4 3 2 1
    born = next((i for i, rows in enumerate(_THINK) if pixel(rows, x, y) == "#"), 9)
    if born > n:
        return BLACK
    return _coral(1 - .24 * (n - born) if born else 1)      # 最外面新长出来的最亮


_CLAWD = (".######.", ".#o##o#.", "########", ".######.", ".##..##.")      # Claude Code 的像素小人，o 是眼睛
_LOOP = 36                      # 一轮的秒数：长一些，跳跃看起来才没有规律


def _hops():
    """随机排好一轮里的每次跳跃：(第几秒, 跳几格)。有时连跳两下。"""
    r, s, hops = random.Random(11), 1.6, []
    while s < _LOOP - 1.5:
        hops.append((s, r.choice((1, 1, 2))))
        s += .85 if r.random() < .25 else r.uniform(1.8, 5.2)
    return hops


_HOPS = _hops()


def clawd(x, y, t):
    """站在最下面，身上像火焰一样从脚下的亮黄烧到头顶的红，慢慢呼吸，偶尔随机跳一下。"""
    lift = 0
    for at, high in _HOPS:
        u = (t * _LOOP - at) / (.3 + .27 * high)
        if 0 <= u < 1:
            lift = round(high * 4 * u * (1 - u))
    row = y - 2 + lift
    if not 0 <= row < 5 or _CLAWD[row][x] != "#":
        return BLACK
    # 4 秒呼吸一次：吸气时烧得更黄更亮，呼气时偏红。火苗的节奏和「火焰」一样
    return _blaze(x, row, TAU * 6 * t, .5 + .5 * sin(TAU * 9 * t))


# Codex
_BALL = ("..####..", ".######.", "########", "########", "########", ".######.", "..####..")
_ball = ramp("#a48eff", "#6a62ff", "#3a48ff", "#2438f0")


def codex_prompt(x, y, t):
    """图标的样子：蓝紫色的球里一个 >_，> 一直亮着，只有 _ 慢慢呼吸。球外面的四个角不亮。"""
    if _BALL[y][x] == ".":
        return BLACK
    c = _ball((x * .6 + y) / 10 + .14 * sin(TAU * 2 * t + x * .5 - y * .3))
    if (x, y) in ((2, 2), (3, 3), (2, 4)):
        return WHITE
    if (x, y) in ((5, 4), (6, 4)):
        return mix(c, WHITE, .55 + .45 * sin(TAU * 5 * t))      # 1.6 秒一次
    return c


_CODE = ("KK.FFF..", ".FF.SSS.", ".KK.FF..", "..FFF.SS", "..SS.FF.", ".K.FFFF.", "KK.SSS..", "FFF.KK..")
_TINT = {"K": (176, 112, 255), "F": (56, 104, 255), "S": (60, 214, 255)}


def codex_code(x, y, t):
    """正在写代码：最下面一行一个字一个字打出来，写完整屏往上滚。"""
    n, u = divmod(t * len(_CODE), 1)
    y += 0 if u < .76 else 1 if u < .88 else 2
    if y % 2:
        return BLACK
    n = int(n) - (6 - y) // 2
    if y == 8:
        return WHITE if x == 0 else BLACK
    head = int(u / .7 * 9) if y == 6 else 9
    if x == min(head, 7) and y == 6 and u < .76:
        return WHITE
    return _TINT.get(_CODE[n % len(_CODE)][x], BLACK) if x < head else BLACK


_CLOUD = ("..##....", ".#####..", "########", ".######.")
_BITS = ((1, 2, 0), (3, 3, .4), (4, 2, .55), (6, 3, .1))


def codex_cloud(x, y, t):
    """一朵云，下面的数据一格一格往上传。"""
    if pixel(_CLOUD, x, y) == "#":
        return _blue((x + y * 1.4) / 12 - t)
    for col, speed, off in _BITS:
        if x == col and y > 3 and y == 6 - int((t * speed * 2 + off) % 1 * 4):
            return 150, 226, 255
    return BLACK


def codex_window(x, y, t):
    """终端窗口：三个小圆点，边框的光绕着走，里面是 >_，光标在闪。"""
    if y == 0 and x < 3:
        return ((255, 70, 62), (255, 200, 40), (30, 210, 90))[x]
    if y in (0, 6) or x in (0, 7):
        return _blue(math.atan2(y - 3, x - 3.5) / TAU - t * 2)
    if (x, y) in ((2, 2), (3, 3), (2, 4)) or (x, y) in ((5, 4), (6, 4)) and (t * 8) % 1 < .6:
        return WHITE
    return BLACK


# Antigravity
_ARCH = ("...##...", "..####..", "..####..", ".##..##.", ".##..##.", "##....##", "#......#")


def anti_arch(x, y, t):
    """标志的彩色拱形：停在原地，颜色沿着它流动。"""
    return vivid(_quad((x - y * .55) / 11 + .62 - t)) if _ARCH[y][x] == "#" else BLACK


def anti_rise(x, y, t):
    """一道道彩色的箭头往上升。"""
    r = y - int(abs(x - 3.5)) + int(t * 16) + 4
    return _FOUR[r // 4 % 4] if r % 4 < 2 else BLACK


def anti_ring(x, y, t):
    """四色圆环在转。"""
    if _BALL[y][x] == "." or math.hypot(x - 3.5, y - 3) < 1.2:
        return BLACK
    i, f = divmod((math.atan2(y - 3, x - 3.5) / TAU - t * 2) % 1 * 4, 1)
    return vivid(mix(_FOUR[int(i)], _FOUR[int(i + 1) % 4], (f - .7) / .3))


_FLOAT = ((1, 1, .0, .25), (1, 2, .5, .1), (2, 1, .25, .6), (1, 1, .5, .75))


def anti_float(x, y, t):
    """四个方块没有重量，慢慢飘来飘去。"""
    t = int(t % 1 * 60) / 60                    # 一起挪动，不会各自乱抖
    for (i, j, a, b), c in zip(_FLOAT, _FOUR):
        if x - round(3 + 3 * sin(TAU * (i * t + a))) in (0, 1) and y - round(2.5 + 2.5 * sin(TAU * (j * t + b))) in (0, 1):
            return c
    return BLACK


codex_title = title("CODEX", lambda c, y, t: _blue(c * 1.2 + y / 14))
claude_title = title("CLAUDE", lambda c, y, t: _ember(.25 + y / 9 + .12 * sin(TAU * 6 * t + c * 14)))
anti_title = title("ANTIGRAVITY", lambda c, y, t: vivid(_quad(c * 1.5 + y / 20)))


# ---- 状态壁纸：给「干活中、做完了、等你批准、出错」用，一眼能认出来。同样是主体够亮、其余全黑 ----
_azure = ramp("#ffffff", "#8fe0ff", "#2f9cff", "#3a5cff")
_amber = ramp("#ff6a10", "#ff9a1c", "#ffd060")
_green = ramp("#4dff9a", "#00e676", "#00c853")
_hot = ramp("#ff1c1c", "#ff4a30", "#ff9a70")
_sunny = ramp("#ffe45c", "#ffc71f", "#ff9a1c")
_RING = ("..####..", ".#....#.", "#......#", "#......#", "#......#", ".#....#.", "..####..")


def work_ring(x, y, t):
    """加载：一段亮光绕着圆圈跑，头是白的，尾巴是蓝的。"""
    behind = (t * 5 - math.atan2(y - 3, x - 3.5) / TAU) % 1     # 离头部多远
    return _azure(behind / .7) if _RING[y][x] == "#" and behind < .7 else BLACK


_GLASS = ("########", ".#....#.", "..#..#..", "...##...", "..#..#..", ".#....#.", "########")
_LYING = ("#......#", "##....##", "#s#..#.#", "#ss##..#", "#s#..#.#", "##....##", "#......#")     # 正在翻身，s 是沙子
_UPPER = ((2, 1), (5, 1), (3, 1), (4, 1), (3, 2), (4, 2))       # 上面的沙子，先漏的在前
_LOWER = ((3, 5), (4, 5), (2, 5), (5, 5), (3, 4), (4, 4))


def work_glass(x, y, t):
    """沙漏：沙子一粒粒漏下去，漏完翻个身重新开始。"""
    sand, frame = (255, 190, 40), _azure(.45 + .3 * sin(TAU * 2 * t + y * .5))
    u = t % 1 / .95 * 7
    if u >= 7:
        return {"#": frame, "s": sand}.get(_LYING[y][x], BLACK)
    n = min(6, int(u))
    if (x, y) in _UPPER[n:] or (x, y) in _LOWER[:n] or (x, y) == (3 + n % 2, 3) and n < 6 and u % 1 > .4:
        return sand
    return frame if _GLASS[y][x] == "#" else BLACK


def _snake():
    """自己玩一局贪吃蛇：每次走最近的路去吃下一颗，吃到就长一节。返回每一步的 (身体, 食物)。"""
    r, body, steps = random.Random(8), [(3, 3), (2, 3), (1, 3)], []
    for _ in range(8):
        food = r.choice([(x, y) for x in range(8) for y in range(7) if (x, y) not in body])
        came, line = {body[0]: None}, [body[0]]
        for at in line:
            for dx, dy in r.sample(((1, 0), (-1, 0), (0, 1), (0, -1)), 4):
                to = at[0] + dx, at[1] + dy
                if 0 <= to[0] < 8 and 0 <= to[1] < 7 and to not in body and to not in came:
                    came[to] = at
                    line.append(to)
        if food not in came:
            break
        path = [food]
        while came[path[-1]]:
            path.append(came[path[-1]])
        for at in path[-2::-1]:
            steps.append((body, food))
            body = [at] + body[:None if at == food else -1]
    return steps + [(body if k // 2 % 2 else [], None) for k in range(8)]       # 一局结束，闪两下


_GAME = _snake()


def work_snake(x, y, t):
    """贪吃蛇：追着红点走，吃一颗长一节。"""
    body, food = _GAME[int(t % 1 * len(_GAME))]
    if (x, y) == food:
        return 255, 60, 60
    if (x, y) in body:
        i = body.index((x, y))
        return _green(i / 9) if i else (230, 255, 190)
    return BLACK


# 每块：颜色、落好以后占的格子。每 4 块正好铺满两行
_PIECES = (((255, 214, 40), ((0, 5), (1, 5), (0, 6), (1, 6))), ((255, 128, 30), ((2, 5), (2, 6), (3, 6), (4, 6))),
           ((70, 120, 255), ((3, 5), (4, 5), (5, 5), (5, 6))), ((255, 90, 170), ((6, 5), (7, 5), (6, 6), (7, 6))),
           ((0, 220, 235), ((0, 6), (1, 6), (2, 6), (3, 6))), ((70, 120, 255), ((7, 5), (5, 6), (6, 6), (7, 6))),
           ((255, 128, 30), ((4, 5), (5, 5), (6, 5), (4, 6))), ((0, 220, 235), ((0, 5), (1, 5), (2, 5), (3, 5))))


def _drop():
    """方块一块块落下，铺满两行就闪白消掉。返回每一步的 {格子: 颜色}。"""
    steps, still = [], {}
    for n, (color, own) in enumerate(_PIECES):
        for up in range(6, -1, -1):
            steps.append({**still, **{(x, y - up): color for x, y in own}})
        still = steps[-1]
        if n % 4 == 3:
            steps += [still, dict.fromkeys(still, WHITE), {}, dict.fromkeys(still, WHITE), {}]
            still = {}
    return steps


_FALLING = _drop()


def work_blocks(x, y, t):
    return _FALLING[int(t % 1 * len(_FALLING))].get((x, y), BLACK)


_CHECK = (".......#", "......##", ".....##.", "#...##..", "##.##...", ".###....", "..#.....")


def done_check(x, y, t):
    """对勾：从左写到右，亮光扫过两次，再从左收走。"""
    t %= 1
    if _CHECK[y][x] != "#" or x >= t / .1 * 8 or t > .94 and x < (t - .94) / .05 * 8:
        return BLACK
    return mix(_green((y + x * .4) / 9), WHITE, 1.1 - abs(x - y * .5 - (t * 2 % 1 * 20 - 6)) / 1.6)


_SHOTS = ((2, 2, (255, 86, 60)), (5, 2, (70, 190, 255)), (3, 3, (255, 206, 50)), (5, 3, (226, 100, 255)))


def done_fireworks(x, y, t):
    """礼花：一个白点升上去，炸开成一圈往外飞的彩色光点。"""
    n, k = divmod(int(t % 1 * 40), 10)                  # 四朵，每朵 10 拍：升 4 拍，散开 6 拍
    cx, cy, color = _SHOTS[n]
    if k < 4:
        return WHITE if x == cx and y == 6 - round(k * (6 - cy) / 4) else BLACK
    dx, dy = abs(x - cx), abs(y - cy)
    if (dx == 0 or dy == 0 or dx == dy) and k - 4 <= max(dx, dy) <= k - 3:
        return mix(WHITE, color, max(dx, dy) / 2)
    return BLACK


_SMILE = (".##..##.", ".##..##.", ".##..##.", "........", "#......#", ".#....#.", "..####..")


def done_smile(x, y, t):
    """笑脸：眼睛和嘴停在原地，有时眨眼，有时只眨一只。"""
    t %= 1
    shut = .30 < t < .34 or x > 3 and .70 < t < .77
    if _SMILE[y][x] != "#" or shut and y in (0, 1):
        return BLACK
    return _sunny((x * .5 + y) / 10 + .16 * sin(TAU * 2 * t + x * .5 - y * .4))


_ASK = ("..####..", ".##..##.", ".....##.", "....##..", "...##...", "........", "...##...")


def wait_ask(x, y, t):
    """问号：橙光从上往下流，下面的点在闪。"""
    if _ASK[y][x] != "#" or y == 6 and t * 6 % 1 > .6:
        return BLACK
    return _amber(.5 + .5 * sin(TAU * 4 * t - y * .8))


_BELL = ("...##...", "..####..", "..####..", "..####..", ".######.", ".######.")


def wait_bell(x, y, t):
    """铃铛：左右摇几下，停一会儿，再摇。"""
    s = (1, 0, -1, 0, 1, 0, -1, 0, 0, 0, 0, 0)[int(t % 1 * 36) % 12]        # 每秒 6 拍
    if y == 6:
        return (255, 240, 200) if x - s * 2 in (3, 4) else BLACK
    if pixel(_BELL, x - (s if y > 1 else 0), y) == "#":
        return _amber(.95 - y * .16 + .12 * sin(TAU * 3 * t))
    return (255, 206, 80) if s and x == (7 if s > 0 else 0) and y < 2 else BLACK


_TALK = (".#####..", "#######.", "#######.", "#######.", ".#####..", ".##.....", ".#......")


def wait_talk(x, y, t):
    """气泡：对话框里三个点一个个冒出来，等你回话。"""
    if pixel(_TALK, x, y) != "#" or y == 2 and x in (1, 3, 5)[:int(t * 16 % 4)]:
        return BLACK
    return _amber(.55 + .45 * sin(TAU * 2 * t - (x + y) * .35))


_CROSS = ("##....##", ".##..##.", "..####..", "...##...", "..####..", ".##..##.", "##....##")


def error_cross(x, y, t):
    """叉号：红光从中间一圈圈往外走。"""
    return _hot(.45 + .5 * sin(TAU * 5 * t - math.hypot(x - 3.5, y - 3) * 1.1)) if _CROSS[y][x] == "#" else BLACK


_ALARM = ("...##...", "..####..", "..#!!#..", ".##!!##.", ".##!!##.", "########", "###!!###")


def error_alarm(x, y, t):
    """警示牌：三角形里一个白色感叹号，底色在红和橙之间跳。"""
    return {"#": (255, 26, 22) if t * 6 % 1 < .5 else (255, 120, 0), "!": WHITE}.get(_ALARM[y][x], BLACK)


def wait_flash(x, y, t):
    """橙色闪：整块灯板一起呼吸。没有给「等你批准」选壁纸时就是它。"""
    k = (.62 + .42 * sin(TAU * 5 * t)) ** (1 / 1.8)       # 灯珠的亮度按正弦走
    return 255 * k, 152 * k, 0


# ---- 每家一套配套的状态，主角不变：Codex 是那颗球，换里面的符号和颜色；Claude 是那个小人，换动作；Antigravity 是那条彩带，换形状 ----
def _ball_state(mark, *hexes):
    """球停在原地，顶上还是 Codex 的蓝紫，下面是状态的颜色，和「提示符」一样轻轻流动。mark(x, y, t) 是白色符号。"""
    tide = ramp(*hexes)

    def f(x, y, t):
        if _BALL[y][x] == ".":
            return BLACK
        if mark(x, y, t):
            return WHITE
        return vivid(tide(.12 + y / 6.5 + .07 * sin(TAU * 2 * t + x * .5 - y * .3)))
    return f


_OK, _NO = ("", "", "......#.", ".#...#..", "..#.#...", "...#...."), ("", ".#....#.", "..#..#..", "...##...", "..#..#..", ".#....#.")
_HEY = ("", "...##...", "...##...", "...##...", "", "...##...")


def codex_run(x, y, t):
    """运行中：球里一个 > 从左边走到右边，走出去了再从左边进来。"""
    if _BALL[y][x] == ".":
        return BLACK
    c = int(t % 1 * 45) % 9 - 1                         # 一步 0.18 秒，9 步走完一趟
    if (x, y) in ((c, 2), (c + 1, 3), (c, 4)):
        return WHITE
    return _ball((x * .6 + y) / 10 + .14 * sin(TAU * 2 * t + x * .5 - y * .3))


codex_ok = _ball_state(lambda x, y, t: pixel(_OK, x, y) == "#" and .03 + x * .012 < t % 1 < .95, "#6f62ff", "#1ea0ff", "#00d890", "#00e070")
codex_ask = _ball_state(lambda x, y, t: pixel(_HEY, x, y) == "#" and t * 8 % 1 < .6, "#7a62ff", "#ff5f96", "#ff8420", "#ff9d1c")
codex_fail = _ball_state(lambda x, y, t: pixel(_NO, x, y) == "#" and t * 8 % 1 < .6, "#7a5cff", "#ff2a78", "#ff2626", "#ff1c1c")


def _blaze(x, row, s, b=.5):
    """小人身上的火焰色：脚下亮黄，头顶红。s 是火苗的节奏，b 越大烧得越黄。"""
    lick = sin(x * 1.9 + 3 * s) + sin(x * .8 - 2 * s + 1) + sin(row * 1.4 + x * 1.1 + 5 * s)
    return tuple(c * (.88 + .12 * b) for c in _ember(-.08 + .72 * row / 4 + .32 * b + .13 * lick))


_KEYBOARD = ("########", "#.####.#")
_TAPS = [(_rnd.randrange(0, 4) + 4 * (n % 2), 5) if n % 8 < 6 else None for n in range(32)]       # 敲六下，停两拍


def clawd_work(x, y, t):
    """小人在敲键盘：两只手轮流落下，敲到的键闪白光。"""
    n = int(t % 1 * len(_TAPS))
    if y > 4:
        return WHITE if (x, y) == _TAPS[n] else (70, 150, 255) if _KEYBOARD[y - 5][x] == "#" else BLACK
    if x in (0, 7):
        lit = y == (4 if _TAPS[n] and (x == 7) == (n % 2 == 1) else 3)
    else:
        lit = y > 0 and _CLAWD[(0, 1, 3, 3)[y - 1]][x] == "#"
    return _blaze(x, y - 1, TAU * 2 * t) if lit else BLACK


_PAPER, _FLY = ((0, 230, 118), (255, 214, 40), (80, 190, 255)), (0, 2, 1, 3, 0, 2, 3, 1)


def clawd_done(x, y, t):
    """小人举起双手一下一下地跳，彩纸从上面飘下来。身体和彩纸踩着同一个节拍动。"""
    n = int(t % 1 * 48)                                 # 每秒 6 拍，一跳 6 拍：站 3 拍，腾空 3 拍
    lift = n % 6 // 3
    row = y - 2 + lift
    if row in ((-1, 0) if lift else (0, 1)) if x in (0, 7) else 0 <= row < 5 and _CLAWD[row][x] == "#":
        return _blaze(x, max(0, row), TAU * 2 * t, .5 + .5 * sin(TAU * 2 * t))
    piece, on = divmod(y - n // 2 - _FLY[x], 4)
    return _PAPER[(x + piece) % 3] if on == 0 and not (0 <= row < 5 and 0 < x < 7) else BLACK


def clawd_ask(x, y, t):
    """小人从左边探出身子挥手，右边一个大感叹号。"""
    if x > 5:
        return mix((255, 190, 40), (255, 236, 170), .5 + .5 * sin(TAU * 6 * t - y * .7)) if y != 5 else BLACK
    row, wave = y - 2, t * 8 % 1 < .5 and t * 2 % 1 < .75
    lit = row in ((-1, 0) if wave else (1, 2)) if x == 4 else x < 4 and 0 <= row < 5 and _CLAWD[row][x + 3] == "#"
    return _blaze(x + 3, max(0, row), TAU * 2 * t, .5 + .5 * sin(TAU * 2 * t)) if lit else BLACK


_burn = ramp("#ffffff", "#ffe66a", "#ffb020", "#ff7a1a")


def anti_launch(x, y, t):
    """标志点火：停在原地，颜色流得更快，下面喷着火。"""
    if _ARCH[y][x] == "#":
        return vivid(_quad((x - y * .55) / 11 + .62 - t * 2))
    t = int(t % 1 * 42) / 42                    # 火苗每秒跳 6 次
    side = abs(x - 3.5)                         # 0.5 中间，1.5 两边
    top, long = (3, 3) if side < 1 else (5, .5) if side < 2 else (9, -9)
    long += .9 * sin(TAU * 11 * t + x * 2.1) + .6 * sin(TAU * 17 * t + x * 1.3)
    return _burn((y - top) / 4 + side * .14) if 0 <= y - top < long else BLACK


def _turn(rows, color):
    """标志 -> 斜着扫过去变成另一个形状 -> 停住 -> 再扫回标志。"""
    def f(x, y, t):
        at = (x + y * .5) / 10.1
        new = at < (t - .16) / .08 and at >= (t - .92) / .08
        return color(x, y, t) if (rows if new else _ARCH)[y][x] == "#" else BLACK
    return f


_cool, _warm = loop("#00d46a", "#1fe0a0", "#28a8ff", "#3186ff", "#28a8ff", "#1fe0a0"), loop("#ffd62a", "#ff9a1c", "#fc4a3d", "#ff9a1c")
anti_ok = _turn(_CHECK, lambda x, y, t: vivid(_cool((x + y * .4) / 11 - t * 2)))
anti_ask = _turn(_ASK, lambda x, y, t: vivid(_warm((x * .4 + y) / 9 - t * 3)))


# (编号, 名字, 色系, 函数, 循环一次的秒数)
WALLS = [
    ("breathe", "呼吸", "紫", breathe, 10), ("flame", "紫焰", "紫", flame, 6),
    ("ripple2", "紫漪", "紫", violet_ripple, 9),
    ("aurora2", "紫极光", "紫", violet_aurora, 14), ("sea2", "紫海", "紫", violet_sea, 13),
    ("haze", "紫霞", "紫", haze, 16), ("neon", "霓虹", "紫", neon, 10), ("gem", "紫晶", "紫", gem, 12),
    ("wisteria", "紫藤", "紫", wisteria, 11), ("lavender", "薰衣草", "紫", lavender, 12),
    ("bloom", "绽放", "紫", bloom, 9), ("pulse", "脉冲", "紫", pulse, 7),
    ("aurora", "极光", "蓝青", aurora, 14), ("ripple", "涟漪", "蓝青", ripple, 9), ("sea", "深海", "蓝青", sea, 13),
    ("sakura", "樱花", "粉", sakura, 12), ("peach", "蜜桃", "粉", peach, 15),
    ("fire", "火焰", "红橙", fire, 6), ("dusk", "日落", "红橙", dusk, 14),
    ("gold", "流金", "金", gold, 10), ("dune", "沙丘", "金", dune, 14),
    ("rain", "数据雨", "绿", rain, 8), ("firefly", "萤火", "绿", firefly, 16),
    ("night", "星空", "多彩", night, 15), ("rainbow", "彩虹", "多彩", rainbow, 10),
    ("codex1", "提示符", "Codex", codex_prompt, 8), ("codex2", "代码流", "Codex", codex_code, 16),
    ("codex3", "云端", "Codex", codex_cloud, 6), ("codex4", "终端", "Codex", codex_window, 8),
    ("codex5", "字幕", "Codex", codex_title, 7),
    ("claude1", "橙星", "Claude", claude_star, 8), ("star", "星芒", "Claude", star, 10),
    ("claude2", "像素小人", "Claude", clawd, _LOOP), ("claude3", "思考", "Claude", claude_think, 10),
    ("claude4", "字幕", "Claude", claude_title, 8),
    ("anti1", "彩拱", "Antigravity", anti_arch, 9), ("anti2", "升空", "Antigravity", anti_rise, 5),
    ("anti3", "四色", "Antigravity", anti_ring, 8), ("anti4", "失重", "Antigravity", anti_float, 12),
    ("anti5", "字幕", "Antigravity", anti_title, 13),
    ("ring", "加载", "状态", work_ring, 6), ("glass", "沙漏", "状态", work_glass, 9),
    ("snake", "贪吃蛇", "状态", work_snake, len(_GAME) / 5), ("blocks", "方块", "状态", work_blocks, len(_FALLING) / 6),
    ("check", "对勾", "状态", done_check, 6), ("boom", "礼花", "状态", done_fireworks, 7),
    ("smile", "笑脸", "状态", done_smile, 9), ("flash", "橙色闪", "状态", wait_flash, 8), ("ask", "问号", "状态", wait_ask, 7),
    ("bell", "铃铛", "状态", wait_bell, 6), ("talk", "气泡", "状态", wait_talk, 8),
    ("cross", "叉号", "状态", error_cross, 7), ("alarm", "警示", "状态", error_alarm, 6),
]
_AT = [w[2] for w in WALLS].index("状态")
WALLS[_AT:_AT] = [
    ("codex_run", "运行", "Codex", codex_run, 8), ("codex_ok", "完成", "Codex", codex_ok, 8),
    ("codex_ask", "请示", "Codex", codex_ask, 8), ("codex_fail", "报错", "Codex", codex_fail, 8),
    ("claude_work", "敲键盘", "Claude", clawd_work, 8), ("claude_ok", "庆祝", "Claude", clawd_done, 8),
    ("claude_ask", "举手", "Claude", clawd_ask, 8),
    ("anti_go", "点火", "Antigravity", anti_launch, 7), ("anti_ok", "彩勾", "Antigravity", anti_ok, 7),
    ("anti_ask", "彩问", "Antigravity", anti_ask, 7),
]
WALLS.sort(key=lambda w: (*BRANDS, "状态").index(w[2]) if w[2] in (*BRANDS, "状态") else -1)      # 同一家的放在一起
WALLS = [(i, n, f, purple(fn, p, 0 if i == "flame" else .32) if f == "紫" else fn, p) for i, n, f, fn, p in WALLS]
BY_ID = {w[0]: w for w in WALLS}
AGENTS = ("codex", "claude", "antigravity")     # 可以各用各的壁纸
# 每个软件看得出来的状态都可以单独配壁纸。Claude 和 Antigravity 看不出「出错」
STATES = {"codex": ("work", "done", "wait", "error"), "claude": ("work", "done", "wait"), "antigravity": ("work", "done", "wait")}
WHEN = {"work": "干活中", "done": "做完了", "wait": "等你批准", "error": "出错"}
SETS = {"codex": {"idle": "codex1", "work": "codex_run", "done": "codex_ok", "wait": "codex_ask", "error": "codex_fail"},   # 每家配套的一整套
        "claude": {"idle": "claude2", "work": "claude_work", "done": "claude_ok", "wait": "claude_ask"},
        "antigravity": {"idle": "anti1", "work": "anti_go", "done": "anti_ok", "wait": "anti_ask"}}
_ACTS = {w for s in SETS.values() for k, w in s.items() if k != "idle"}
ROUND = [w[0] for w in WALLS if w[2] != "状态" and w[0] not in _ACTS]      # 按「上一个 / 下一个壁纸」默认会轮到的
OLD = ["aurora", "ripple", "star", "rain"]      # 旧版按序号保存


def clean_speed(v):
    """壁纸速度倍数，0.25~3。"""
    return max(.25, min(3.0, float(v))) if isinstance(v, (int, float)) else 1.0


def load_look(path, brightness=80):
    """外观设置：{"wallpaper": 统一用的壁纸, "split": 是不是每个软件用自己的, "apps": {软件: 平时的壁纸},
    "states": {软件: {状态: 壁纸}}, "enabled": [参与切换的], "brightness": 亮度, "speed": 速度倍数,
    "board": 灯板是不是改成显示三家总览}。"""
    try:
        raw = json.loads(retry(lambda: path.read_text("utf-8")))
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, ValueError, AttributeError):
        raw = {}
    wall = raw.get("wallpaper")
    if isinstance(wall, int):
        wall = OLD[wall % 4]
    enabled = raw.get("enabled")
    enabled = [w[0] for w in WALLS if w[0] in enabled] if isinstance(enabled, list) else []
    own = raw.get("apps") if isinstance(raw.get("apps"), dict) else {}
    when = raw.get("states") if isinstance(raw.get("states"), dict) else {}
    bright = raw.get("brightness")
    return {"wallpaper": wall if wall in BY_ID else WALLS[0][0], "enabled": enabled or list(ROUND),
            "split": raw.get("split") is True, "apps": {a: own[a] for a in AGENTS if own.get(a) in list(BY_ID)},
            "states": {a: clean_states(a, when.get(a)) for a in AGENTS},
            "brightness": max(5, min(127, bright)) if isinstance(bright, int) else brightness,
            "speed": clean_speed(raw.get("speed")), "board": raw.get("board") is True}


def clean_states(app, raw):
    """只留下这个软件认得的状态和存在的壁纸。"""
    return {s: raw[s] for s in STATES[app] if raw.get(s) in list(BY_ID)} if isinstance(raw, dict) else {}


def own_wall(look, app, state):
    """给这个软件的这个状态单独选的壁纸，没选过就是空。"""
    return look.get("split") and look.get("states", {}).get(app, {}).get(state) or None


def wall_of(look, app, state=None):
    """控制某个软件时该用哪款壁纸：先看这个状态的，再看它平时的，都没选过就用统一的那款。"""
    return own_wall(look, app, state) or look.get("split") and look["apps"].get(app) or look["wallpaper"]


def changed(old, new):
    """每个软件不同时，新设置里换过的壁纸，用来在灯板上先看一眼。"""
    if not (old.get("split") and new.get("split")):
        return []
    every = lambda k: {(a, s): wall_of(k, a, s) for a in AGENTS for s in (None, *STATES[a]) if not s or own_wall(k, a, s)}
    was = every(old)
    return list(dict.fromkeys(w for at, w in every(new).items() if was.get(at) != w))


def save_look(path, look):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(look, ensure_ascii=False), "utf-8")
    retry(lambda: os.replace(tmp, path))


def brand_bar(app, i, state, t, now, danger=False, alone=False):
    """总览里表示厂家的那一排，第 i 格，共 8 格。一直是这家自己的颜色；干活中有一段白光从左往右走，等你批准时一闪一闪，
    危险命令闪红色。alone：做完或出错的会话不在下面那排里，只能在这里变绿、变红。t 是壁纸的时钟，闪烁用 now，和会话灯一起闪。"""
    if state == "wait" and now % .8 >= .5:
        return BLACK
    if danger or alone and state == "error":
        return 255, 30, 20
    if alone and state == "done":
        return 0, 214, 96
    if state == "work" and int(t * 7) % 10 - 1 <= i <= int(t * 7) % 10:
        return WHITE
    v = i / 8 * .8 + .1 * sin(TAU * t / 6)
    return vivid(_ball(v + .1) if app == "codex" else _ember(.3 + .6 * v) if app == "claude" else _quad(v % 1))


def led(color, k=1.0):
    """屏幕颜色 -> 灯珠数值（0~127），做伽马校正，否则暗部会发白。"""
    return (3, *(max(0, min(127, round(127 * (max(0, c) / 255) ** 1.8 * k))) for c in color))


def cells(paint):
    """paint(x, y) -> 灯光，铺满第 7~1 行。"""
    return {(7 - y) * 10 + x + 1: paint(x, y) for y in range(7) for x in range(8)}


def render(wall, now, k):
    _, _, family, fn, period = BY_ID[wall]
    t = now / period % 1
    out = cells(lambda x, y: led(fn(x, y, t), k))
    if family == "紫":
        out = {n: (m, max(r, math.ceil(b * RED)), g, b) for n, (m, r, g, b) in out.items()}
    return out


def frames(wall, fps=10):
    """网页预览用：每帧 56 个颜色拼成的十六进制字符串。"""
    _, _, _, fn, period = BY_ID[wall]
    n = round(period * fps)
    return ["".join("%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in fn(x, y, i / n))
                    for y in range(7) for x in range(8)) for i in range(n)]
