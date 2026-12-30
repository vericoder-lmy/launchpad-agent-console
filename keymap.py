# -*- coding: utf-8 -*-
"""按键配置：每个键的功能、颜色。主程序和网页设置共用，保存在 data/keymap.json。"""
import json
import os
import re
import time
from pathlib import Path

FILE = Path(__file__).parent / "data" / "keymap.json"
KEYS = [r * 10 + c for r in range(9, 0, -1) for c in range(1, 10) if r * 10 + c != 99]  # 99 是标志灯，不能按
EFFORT = {"low": "轻度", "medium": "中", "high": "高", "xhigh": "极高", "ultra": "Ultra"}

# 分组 -> [(功能, 名字, 默认颜色, 说明)]
GROUPS = [
    ("会话", [(f"session:{i}", f"会话 {i}", None, "跳到这个会话。颜色由会话状态决定") for i in range(1, 9)] + [
        ("prev_session", "上一个会话", "#125c64", "切到相邻的上一个会话"),
        ("next_session", "下一个会话", "#125c64", "切到相邻的下一个会话"),
        ("new_session", "新会话", "#803cc8", "在当前软件里新建会话"),
        ("find_waiting", "找等我的", "#c87814", "跳到最需要你处理的会话：等批准、出错、做完未看"),
    ]),
    ("切换软件", [
        ("app:codex", "Codex", "#6ec8ff", "调出 Codex。平时跟随壁纸，按下时浅蓝色呼吸 2 秒"),
        ("app:claude", "Claude", "#ff7a30", "调出 Claude 桌面版。平时跟随壁纸，按下时橙色呼吸 2 秒"),
        ("app:antigravity", "Antigravity", "#28b4dc", "调出 Antigravity。平时跟随壁纸，按下时彩虹色呼吸 2 秒"),
        ("overview", "三家总览", "#b478ff", "灯板变成三家 AI 的总览：每家两排，上排是厂家的颜色，下排是会话的状态，按一下跳过去。按住 1 秒回到壁纸。网页右上方和托盘里也能开关"),
    ]),
    ("审批", [
        ("approve", "批准", "#1eb254", "按住 0.5 秒批准，危险命令 1.5 秒。有请求时才亮起"),
        ("deny", "拒绝", "#d62c28", "短按拒绝。有请求时才亮起"),
    ]),
    ("输入", [
        ("send", "发送", "#eeeeee", "发送输入框里的内容。当前软件在前台时有效"),
        ("voice", "语音", "#fad028", "在 Codex、Claude、Antigravity 里用它们自带的听写，在其他软件里用 Windows 语音输入。短按开始、再按结束；或按住说、松开结束"),
        ("stop", "停止", "#d62c28", "停止当前软件正在做的事"),
        ("force_send", "强制发送", "#1eb254", "不管在哪个软件，直接按一下回车。平时跟随壁纸，按下时呼吸 2 秒"),
        ("sys_voice", "系统语音", "#fad028", "Windows 自带的语音输入（Win+H），任何软件的输入框都能用，再按一次关闭。平时跟随壁纸，按下时呼吸 2 秒"),
    ]),
    ("推理强度", [(f"effort:{k}", v, "#7846d7", "切到这一档。灯亮到当前档位。只支持 Codex") for k, v in EFFORT.items()]),
    ("灯光", [
        ("wall", "壁纸", None, "显示动态壁纸，按下没有作用"),
        ("wall_prev", "上一个壁纸", None, "换成上一个动态壁纸"),
        ("wall_next", "下一个壁纸", None, "换成下一个动态壁纸"),
        ("brightness", "亮度", "#968c70", "换一档亮度，共 4 档"),
        ("speed", "壁纸速度", "#968c70", "换一档壁纸速度，从 0.25 倍到 3 倍，共 6 档"),
    ]),
    ("自定义", [
        ("text", "填入文字", "#682c8a", "把一段文字填进当前软件的输入框，不会自动发送"),
        ("shortcut", "Codex 快捷键", "#125c64", "先把 Codex 调到前台，再按下快捷键"),
        ("shortcut_any", "通用快捷键", "#3a5a8c", "发给当前正在用的窗口，不限 Codex"),
        ("open", "打开网址或程序", "#2f7d5b", "打开网址、文件、文件夹或程序"),
        ("none", "空", None, "不亮，也没有功能"),
    ]),
]
ACTIONS = {a: (name, color, tip) for _, items in GROUPS for a, name, color, tip in items}
NEED_VALUE = {"text": 2000, "shortcut": 60, "shortcut_any": 60, "open": 1000}
NAMED = ("enter esc tab space backspace delete insert home end pageup pagedown up down left right "
         + " ".join(f"f{i}" for i in range(1, 25))).split()
MODS = ("ctrl", "shift", "alt", "win")
PUNCT = "`-=[]\\;',./"


def entry(action, value="", label="", color=...):
    return {"action": action, "value": value, "label": label,
            "color": ACTIONS[action][1] if color is ... else color}


def defaults():
    keys = {n: entry("wall") for n in KEYS}
    top = "prev_session next_session deny approve new_session wall_prev wall_next brightness".split()
    side = "effort:ultra effort:xhigh effort:high effort:medium effort:low send voice stop".split()
    keys.update({91 + i: entry(a) for i, a in enumerate(top)})
    keys.update({89 - i * 10: entry(a) for i, a in enumerate(side)})
    keys.update({80 + i: entry(f"session:{i}") for i in range(1, 9)})
    keys.update({11: entry("app:codex"), 12: entry("app:claude"), 13: entry("app:antigravity"),
                 14: entry("overview"), 18: entry("force_send")})
    return keys


def combo(text):
    """检查并整理快捷键，例如 'Ctrl + Shift + G' -> 'ctrl+shift+g'。无效时抛 ValueError。"""
    parts = [p.strip().lower() for p in str(text).split("+")]
    mods, key = parts[:-1], parts[-1]
    if not key or key in MODS and mods or len(set(mods)) != len(mods) or any(m not in MODS for m in mods):
        raise ValueError(f"快捷键写法不对：{text}")
    if key not in NAMED and key not in MODS and not (len(key) == 1 and (key.isascii() and key.isalnum() or key in PUNCT)):
        raise ValueError(f"不认识的按键：{key}")
    return "+".join([m for m in MODS if m in mods] + [key])


def clean(raw):
    """检查整份配置，返回 {编号: 设置}。缺少的键用默认值。"""
    out = defaults()
    if not isinstance(raw, dict):
        raise ValueError("配置格式不对")
    for k, v in raw.items():
        num = int(k)
        if num not in out or not isinstance(v, dict) or v.get("action") not in ACTIONS:
            raise ValueError(f"按键 {k} 的设置无效")
        action, value = v["action"], str(v.get("value") or "").strip()
        label, color = str(v.get("label") or "").strip()[:12], v.get("color")
        if color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(color)):
            raise ValueError(f"按键 {k} 的颜色无效")
        if action in NEED_VALUE:
            if not value:
                raise ValueError(f"「{label or ACTIONS[action][0]}」还没有填内容")
            if len(value) > NEED_VALUE[action]:
                raise ValueError(f"「{label or ACTIONS[action][0]}」的内容太长")
            if action.startswith("shortcut"):
                value = combo(value)
        else:
            value = ""
        out[num] = {"action": action, "value": value, "label": label, "color": color}
    return out


def load(path=FILE):
    try:
        return clean(json.loads(retry(lambda: Path(path).read_text("utf-8"))))
    except FileNotFoundError:
        return defaults()


def retry(work):
    """网页和控制台可能同时读写一个文件，Windows 会短暂拒绝，稍等再试。"""
    for _ in range(20):
        try:
            return work()
        except PermissionError:
            time.sleep(.02)
    return work()


def save(keys, path=FILE):
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({str(k): v for k, v in clean(keys).items()}, ensure_ascii=False, indent=1), "utf-8")
    retry(lambda: os.replace(tmp, path))


def rgb255(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
