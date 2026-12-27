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


def star(x, y, t):
    dx, dy = x - 3.5, y - 3
    d, a = math.hypot(dx, dy), math.atan2(dy, dx)
    beat = .5 + .5 * sin(TAU * t * 2)
    ray = .5 + .5 * cos(8 * a + TAU * t * 2)
    v = max(0, 1.25 - d / (2.6 + 1.5 * beat)) * (.35 + .65 * ray) if d > .8 else 1
    return mix((20, 10, 7), (232, 122, 78), v)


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


# ---- 三家 AI 的专属壁纸：标志和配色取自各家的图标 ----
_clay = ramp("#1a0804", "#7a2e16", "#d97757", "#f2b896", "#fff0e2")
_iris = ramp("#0a0838", "#2a30d8", "#5f86ff", "#b1a7ff", "#f4f2ff")
_quad = loop("#3186ff", "#00b95c", "#ffe432", "#fc413d", "#a05cf0")


_STAR = ("#..##..#", ".#.##.#.", "..####..", "########", "..####..", ".#.##.#.", "#..##..#")


def claude_star(x, y, t):
    """标志的放射形：光从中心沿着每一道往外走，整体慢慢呼吸。"""
    d = math.hypot(x - 3.5, y - 3)
    out = .5 + .5 * sin(TAU * 3 * t - d * 1.15)
    turn = .5 + .5 * cos(math.atan2(y - 3, x - 3.5) * 2 - TAU * t)
    if _STAR[y][x] == ".":
        return mix((20, 7, 4), (92, 34, 18), .5 * out * turn)
    if d < 1:
        return mix((240, 130, 88), (255, 214, 180), .5 + .5 * sin(TAU * 3 * t))
    return mix((128, 46, 24), (236, 112, 70), .25 + .5 * out + .25 * turn)


_CLAWD = ("........", ".######.", ".#o##o#.", "########", ".######.")      # Claude Code 的像素小人，o 是眼睛


def clawd(x, y, t):
    step = int(t * 16) % 16
    hop = 1 if step in (6, 7) else 0                # 走一会儿跳一下
    ground = (66, 26, 14) if (x + int(t * 32)) % 4 else (150, 66, 40)
    row = y + hop
    if row < 5 and _CLAWD[row][x] == "#" or row == 2 and _CLAWD[2][x] == "o" and step in (2, 11):       # 眨眼
        return mix((217, 100, 62), (240, 140, 100), (5 - row) / 5)
    if row == 5 and x in ((1, 5) if step % 2 else (2, 6)) or row == 5 and hop and x in (1, 2, 5, 6):
        return 190, 84, 52
    return ground if y == 6 else (16, 6, 4)


def clay(x, y, t):
    return _clay(.08 + .9 * flow(x, y, t, .9) ** 1.35)


_BLOB = ("..####..", ".######.", "########", "########", "########", ".######.", "..####..")


def codex_prompt(x, y, t):
    """图标的样子：蓝紫色云团里一个 >_，光标在闪。"""
    if (x, y) in ((2, 2), (3, 3), (2, 4)) or (x, y) in ((4, 4), (5, 4)) and (t * 8) % 1 < .6:
        return 255, 255, 255
    k = .5 + .5 * sin(TAU * t + x * .5 - y * .3)
    c = mix(mix((177, 160, 255), (57, 65, 255), y / 6), (120, 150, 255), k * .5)
    edge = _BLOB[y][x] == "."
    swell = .5 + .5 * sin(TAU * 2 * t + math.atan2(y - 3, x - 3.5) * 3)
    return mix((8, 8, 40), c, .1 + .25 * swell if edge else .62 + .2 * k)


_code = random.Random(5)
_LINES = [(_code.randrange(3), _code.randint(1, 3), _code.randint(1, 3), _code.random()) for _ in range(14)]


def codex_code(x, y, t):
    """代码一行一行往上滚，最下面一行正在打字。"""
    at = t * 14
    n, typed = int(at), at % 1
    indent, a, b, tint = _LINES[(n - (6 - y)) % 14]
    end = indent + a + 1 + b
    if y == 6:
        head = int(typed * 9)
        if x == min(head, end, 7):
            return 255, 255, 255
        if x > head:
            return 8, 8, 34
    c = (150, 130, 255) if tint < .5 else (64, 110, 255)
    on = indent <= x < indent + a or indent + a < x < end
    if not on:
        return 8, 8, 34
    return mix((8, 8, 34), c if x < indent + a else (214, 206, 255), .35 + .65 * y / 6)


def codex_cloud(x, y, t):
    return _iris(.06 + .92 * flow(x, y, t, .85) ** 1.3)


_ARCH = ("...##...", "..####..", "..####..", ".##..##.", ".##..##.", "##....##", "#......#")


def anti_arch(x, y, t):
    """标志的彩色拱形在空中飘，颜色沿着它流动。"""
    lift = .5 + .5 * sin(TAU * 2 * t)               # 0~1 格，两行之间按比例混合
    on = 0
    for row, k in ((y, 1 - lift), (y + 1, lift)):
        if 0 <= row < 7 and _ARCH[row][x] == "#":
            on += k
    c = _quad((x - y * .55) / 11 + .62 - t)
    if on:
        return mix((6, 8, 18), c, on ** .8)
    return mix((6, 8, 18), c, .16 * lift * max(0, y - 3) / 3)


_MOTES = [(i % 8, (i * 5 % 13) / 13, 1 + i % 2, i % 4) for i in range(13)]
_FOUR = ((49, 134, 255), (0, 205, 105), (255, 214, 40), (252, 65, 61))


def anti_rise(x, y, t):
    """四色光点挣脱重力往上飘，后面拖着尾巴。"""
    out = [5, 7, 18]
    for cx, off, speed, tint in _MOTES:
        if cx != x:
            continue
        d = y - (8 - ((t * speed + off) % 1) * 13)
        v = max(0, 1 + d if d < 0 else (1 - d / 5) ** 1.8 if d < 5 else 0)
        for i in range(3):
            out[i] += _FOUR[tint][i] * v
    return tuple(min(255, c) for c in out)


def anti_flow(x, y, t):
    k = .84 + .16 * sin(TAU * 2 * t + x * .5 + y * .7)
    return tuple(c * k for c in _quad((x * .8 + y + 1.6 * sin(TAU * t + x * .5)) / 14 - t))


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
    ("star", "星芒", "红橙", star, 10), ("fire", "火焰", "红橙", fire, 6), ("dusk", "日落", "红橙", dusk, 14),
    ("gold", "流金", "金", gold, 10), ("dune", "沙丘", "金", dune, 14),
    ("rain", "数据雨", "绿", rain, 8), ("firefly", "萤火", "绿", firefly, 16),
    ("night", "星空", "多彩", night, 15), ("rainbow", "彩虹", "多彩", rainbow, 10),
    ("codex1", "提示符", "Codex", codex_prompt, 8), ("codex2", "代码流", "Codex", codex_code, 9),
    ("codex3", "云端", "Codex", codex_cloud, 14),
    ("claude1", "橙星", "Claude", claude_star, 10), ("claude2", "像素小人", "Claude", clawd, 5),
    ("claude3", "陶土", "Claude", clay, 15),
    ("anti1", "彩拱", "Antigravity", anti_arch, 9), ("anti2", "升空", "Antigravity", anti_rise, 8),
    ("anti3", "四色", "Antigravity", anti_flow, 12),
]
WALLS = [(i, n, f, purple(fn, p, 0 if i == "flame" else .32) if f == "紫" else fn, p) for i, n, f, fn, p in WALLS]
BY_ID = {w[0]: w for w in WALLS}
AGENTS = ("codex", "claude", "antigravity")     # 可以各用各的壁纸
OLD = ["aurora", "ripple", "star", "rain"]      # 旧版按序号保存


def clean_speed(v):
    """壁纸速度倍数，0.25~3。"""
    return max(.25, min(3.0, float(v))) if isinstance(v, (int, float)) else 1.0


def load_look(path, brightness=80):
    """外观设置：{"wallpaper": 统一用的壁纸, "split": 是不是每个软件用自己的, "apps": {软件: 壁纸},
    "enabled": [参与切换的], "brightness": 亮度, "speed": 速度倍数}。"""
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
    bright = raw.get("brightness")
    return {"wallpaper": wall if wall in BY_ID else WALLS[0][0], "enabled": enabled or list(BY_ID),
            "split": raw.get("split") is True, "apps": {a: own[a] for a in AGENTS if own.get(a) in list(BY_ID)},
            "brightness": max(5, min(127, bright)) if isinstance(bright, int) else brightness,
            "speed": clean_speed(raw.get("speed"))}


def wall_of(look, app):
    """控制某个软件时该用哪款壁纸。还没单独选过的，用统一的那款。"""
    return look.get("split") and look["apps"].get(app) or look["wallpaper"]


def save_look(path, look):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(look, ensure_ascii=False), "utf-8")
    retry(lambda: os.replace(tmp, path))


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
