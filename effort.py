# -*- coding: utf-8 -*-
"""设置 Codex 的推理强度：展开输入框旁的强度菜单，用左右键移动，读回档位核对，再收起。

全程靠界面的无障碍信息定位和核对，不靠坐标。菜单没打开、没得到焦点时不发按键。
"""
import re
import sys
import threading
import time
from pathlib import Path

import actions

sys.path.insert(0, str(Path(__file__).parent / "vendor"))
actions.VK.update({"left": 0x25, "right": 0x27})
actions.EXTENDED.update({0x25, 0x27})
POS = re.compile(r"第\s*(\d+)\s*项\D*(\d+)\s*项|(\d+)\s+of\s+(\d+)", re.I)
ORDER = ["low", "medium", "high", "xhigh", "max", "ultra"]
LABELS = {"low": ("轻度", "低", "light", "low"), "medium": ("中", "标准", "medium", "standard"), "high": ("高", "high"),
          "xhigh": ("极高", "超高", "extra high", "xhigh"), "max": ("最高", "最大", "max", "maximum"),
          "ultra": ("ultra", "极限")}
UIA_TYPE, BUTTON, EDIT, TEXT, MENU, ITEM = 30003, 50000, 50004, 50020, 50009, 50011
SLIDER = re.compile(r"强度|effort|reasoning|intelligence", re.I)
EXPAND = 10005


class Failed(Exception):
    pass


def _wait(fn, secs, step=.04):
    end = time.monotonic() + secs
    while True:
        got = fn()
        if got or time.monotonic() > end:
            return got
        time.sleep(step)


class _Menu:
    def __init__(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        self.err = comtypes.COMError
        self.mod = comtypes.client.GetModule("UIAutomationCore.dll")
        self.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                                interface=self.mod.IUIAutomation)
        hwnd = actions._window()
        if not hwnd:
            raise Failed("没有找到 Codex 窗口")
        self.win = self.uia.ElementFromHandle(hwnd)
        self.button = _wait(self._button, 2, .2)    # 第一次读取时界面信息可能还没准备好
        if not self.button:
            raise Failed("没找到强度按钮，请先打开一个会话")
        self.exp = self.button.GetCurrentPattern(EXPAND).QueryInterface(self.mod.IUIAutomationExpandCollapsePattern)

    def _all(self, root, kind):
        found = root.FindAll(4, self.uia.CreatePropertyCondition(UIA_TYPE, kind))
        return [found.GetElement(i) for i in range(found.Length)]

    def _button(self):
        """输入框旁的模型按钮：名字形如「GPT-6.3 Astra   中」，且可以展开。取最靠下的一个。"""
        hits = []
        for b in self._all(self.win, BUTTON):
            if re.match(r"(gpt|codex|o\d|deepseek|claude)[\w.\- ]*\s{2,}\S", b.CurrentName or "", re.I) \
                    and b.GetCurrentPattern(EXPAND):
                hits.append((b.CurrentBoundingRectangle.top, b))
        return max(hits, key=lambda h: h[0])[1] if hits else None

    def position(self):
        """菜单里的 (第几档, 共几档)，没打开时返回 None。"""
        try:
            for menu in self._all(self.win, MENU):
                for t in self._all(menu, TEXT):
                    m = POS.search(t.CurrentName or "")
                    if m:
                        a, b = [int(x) for x in m.groups() if x]
                        return a, b
        except self.err:
            pass
        return None

    def focused(self):
        """键盘焦点确实在强度那一项上。"""
        try:
            name = self.uia.GetFocusedElement().CurrentName or ""
        except self.err:
            return False
        return bool(SLIDER.search(name))

    def grab(self):
        """等滑块得到焦点；没有就主动把焦点放上去。"""
        for _ in range(3):
            if _wait(self.focused, .3):
                return True
            try:
                for menu in self._all(self.win, MENU):
                    for item in self._all(menu, ITEM):
                        if SLIDER.search(item.CurrentName or ""):
                            item.SetFocus()
            except self.err:
                pass
        return self.focused()

    def to_composer(self):
        """把光标放回输入框（按钮上方最近的编辑框），这样接着就能说话、打字、发送。"""
        try:
            top = self.button.CurrentBoundingRectangle.top
            hits = [(top - e.CurrentBoundingRectangle.bottom, e) for e in self._all(self.win, EDIT)
                    if e.CurrentIsKeyboardFocusable and "ProseMirror" in (e.CurrentClassName or "")]
            hits = [h for h in hits if h[0] > -40]
            if hits and actions.is_front():
                min(hits, key=lambda h: h[0])[1].SetFocus()
        except self.err:
            pass

    def is_open(self):
        try:
            return self.exp.CurrentExpandCollapseState == 1
        except self.err:
            return False

    def open(self):
        for _ in range(3):
            try:
                if not self.is_open():
                    self.exp.Expand()
            except self.err:            # 上一次还在收起
                pass
            if _wait(self.position, .8):
                return
        raise Failed("强度菜单没有打开")

    def close(self):
        """只有焦点确实在菜单里才发 Esc，否则可能会中断正在跑的任务。"""
        for _ in range(3):
            if not self.is_open():
                return
            if actions.is_front() and self.grab():
                actions.press("esc")
            if _wait(lambda: not self.is_open(), .5):
                time.sleep(.1)
                return


def name_to_effort(button_text):
    """「GPT-6.3 Astra   极高」-> xhigh。"""
    label = re.split(r"\s{2,}", button_text.strip())[-1].strip().lower()
    return next((k for k, names in LABELS.items() if label in names), None)


def set_level(effort):
    """effort 是 low/medium/high/xhigh/max/ultra。返回按钮上显示的文字。"""
    if not actions.bring_front():
        raise Failed("没有找到 Codex 窗口")
    menu = _Menu()
    text = lambda: menu.button.CurrentName or ""
    start = name_to_effort(text())
    if start is None:
        raise Failed(f"不认识当前档位：{text()[-20:]}")
    if start == effort and not menu.is_open():
        menu.to_composer()
        return re.sub(r"\s+", " ", text())
    want = ORDER.index(effort)
    try:
        menu.open()

        def step(key):
            """按一下并等档位变化，返回新的档位。"""
            for _ in range(2):
                old = menu.position()
                if not menu.grab() or not actions.is_front():
                    raise Failed("强度滑块没有得到焦点，已停止")
                actions.press(key)
                if _wait(lambda: menu.position() not in (None, old), .8):
                    time.sleep(.03)
                    return name_to_effort(text())
            return None

        now, passed = start, False
        for _ in range(8):
            if now == effort:
                return re.sub(r"\s+", " ", text())
            if now is None:
                break
            up = ORDER.index(now) < want
            if up != (ORDER.index(start) < want):
                passed = True           # 越过去了，说明没有这一档
                break
            now = step("right" if up else "left")
        for _ in range(8):              # 没成功：退回原来的档位
            now = name_to_effort(text())
            if now in (start, None):
                break
            if step("right" if ORDER.index(now) < ORDER.index(start) else "left") is None:
                break
        raise Failed("当前模型的滑块上没有这一档" if passed or now == start else "没能调到指定档位")
    finally:
        menu.close()
        if not menu.is_open():
            menu.to_composer()


class Setter:
    """在后台线程里执行，避免灯光停顿。连续按时只执行最后一次。"""

    def __init__(self, set_fn=set_level):
        self.set_fn = set_fn
        self.lock = threading.Lock()
        self.want = None
        self.busy = False
        self.results = []           # (档位, 结果或异常)

    def request(self, level):        # level 是档位名
        with self.lock:
            self.want = level
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self.lock:
                level, self.want = self.want, None
                if level is None:
                    self.busy = False
                    return
            try:
                out = self.set_fn(level)
            except Exception as e:
                out = e
            self.results.append((level, out))
