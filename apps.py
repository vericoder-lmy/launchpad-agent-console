# -*- coding: utf-8 -*-
"""Claude 桌面版和 Antigravity 的读取与操作（Codex 走 codex_watch / approvals）。

- 会话列表、按钮：读窗口的无障碍信息（最小化时也能读），按名字定位，不靠坐标。
- Antigravity 的运行状态：只读 ~/.gemini/antigravity/conversation_summaries.db。
- 所有操作在一个后台线程里做，结果放进 results，由主程序提示。
"""
import ctypes as C
import queue
import re
import sqlite3
import sys
import threading
import time
from collections import namedtuple
from pathlib import Path

import actions
from codex_watch import DONE, IDLE, WAIT, WORK

sys.path.insert(0, str(Path(__file__).parent / "vendor"))
EXE = {"codex": "chatgpt.exe", "claude": "claude.exe", "antigravity": "antigravity.exe"}
NAMES = {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"}
AGDB = Path.home() / ".gemini/antigravity/conversation_summaries.db"
LINK, BUTTON = 50005, 50000
NOT_CHAT = {"new conversation", "plugins", "新对话", "新建对话", "插件"}
DICTATE = re.compile(r"dictat|听写", re.I)
STOP = re.compile(r"^(stop|停止)( response| generating| claude|回复|生成)?$", re.I)
KEYS = r"[\s\W\d]*((ctrl|cmd|enter|return|esc|escape)[\s\W\d]*)*$"         # 按钮名字后面可能带着快捷键
ALLOW = re.compile("^(allow once|允许一次|仅允许一次)" + KEYS, re.I)
DENY = re.compile("^(deny|decline|拒绝)" + KEYS, re.I)
HOLD = 2.0                  # 连续等这么久才亮灯：自动批准时会闪一下等待，那不用用户管
# 读到的内容：titles 前 8 个会话，current 当前会话的位置，lights 每个会话的状态，
# waiting 当前会话在等批准（要亮灯提醒），pending 此刻有请求（不管等了多久，按批准键就有效）
View = namedtuple("View", "titles current lights waiting pending", defaults=((), None, (), False, False))


class Failed(Exception):
    pass


def current_index(app, titles, window):
    """从窗口标题看当前是哪个会话。Antigravity 的标题是「会话 - 项目」，太长会截断。"""
    if app == "claude":
        name = re.sub(r"\s*[—-]\s*Claude$", "", window)
        return titles.index(name) if name in titles else None
    best = [(len(t), i) for i, t in enumerate(titles) if window == t or window.startswith(t + " - ")]
    if best:
        return max(best)[1]
    cut = window.split(" - ")[0]
    if cut.endswith("...") and len(cut) > 8:
        return next((i for i, t in enumerate(titles) if t.startswith(cut[:-3])), None)
    return None


class AgDb:
    """Antigravity 会话状态。从运行变成空闲算「做完未看」。
    等待标记和它自己界面的规则一样：有等待步骤，并且会话没有被终止。"""

    def __init__(self, path=AGDB):
        self.path, self.rows, self.done = Path(path), [], set()
        self.since = {}         # 会话 -> 从什么时候开始等

    def poll(self, alive=True):
        if not alive:           # 软件关了，数据库里留着的状态是旧的
            self.rows, self.since = [], {}
            return
        if not self.path.exists():
            return
        try:
            con = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True, timeout=.3)
            try:
                rows = con.execute("select conversation_id, title, status, has_waiting_steps and not killed from conversation_summaries "
                                   "where nesting_depth=0 order by last_modified_time desc limit 60").fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return
        was = {r[0] for r in self.rows if "RUNNING" in (r[2] or "") or "BUSY" in (r[2] or "")}
        self.rows, now = rows, time.monotonic()
        self.since = {r[0]: self.since.get(r[0], now) for r in rows if r[3]}
        for cid, _, status, _ in rows:
            if cid in was and (status or "").endswith("IDLE"):
                self.done.add(cid)
            elif not (status or "").endswith("IDLE"):
                self.done.discard(cid)

    def pending(self, title):
        return any(r[1] == title and r[3] for r in self.rows)

    def light(self, title, seen=False):
        row = next((r for r in self.rows if r[1] == title), None)
        if not row:
            return IDLE
        if row[3]:
            return WAIT if time.monotonic() - self.since[row[0]] >= HOLD else WORK
        if not (row[2] or "").endswith(("IDLE", "UNSPECIFIED")):
            return WORK
        if seen:
            self.done.discard(row[0])
        return DONE if row[0] in self.done else IDLE

    def lights(self):
        return [self.light(r[1]) for r in self.rows if r[1]]


class Desk:
    """后台线程：定时读当前软件的窗口，并执行按键动作。"""

    def __init__(self, db=None, start=True):
        self.view = {"claude": View(), "antigravity": View()}
        self.db = db or AgDb()
        self.mode = "codex"
        self.jobs, self.results = queue.Queue(), []
        self.uia = None
        self.poked = 0
        self.asked = None           # Claude 的批准按钮从什么时候开始出现
        self.alive = (0, True)      # Antigravity 在不在运行：(上次检查时间, 结果)
        if start:
            threading.Thread(target=self._run, daemon=True).start()

    def do(self, app, what, arg=None, num=None):
        self.jobs.put((app, what, arg, num, time.monotonic()))

    def _run(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        self.err = comtypes.COMError
        self.mod = comtypes.client.GetModule("UIAutomationCore.dll")
        self.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                                interface=self.mod.IUIAutomation)
        while True:
            try:
                app, what, arg, num, born = self.jobs.get(timeout=1)
            except queue.Empty:
                self.refresh()
                continue
            if time.monotonic() - born > 3:         # 排队太久的按键不再执行，免得意外
                continue
            try:
                self.results.append((num, True, self.act(app, what, arg)))
            except Failed as e:
                self.results.append((num, False, str(e)))
            except (self.err, OSError):
                self.results.append((num, False, f"{NAMES[app]} 界面没有响应，请再按一次"))
            self.refresh()

    # ---- 读 ----
    def poll(self):
        if time.monotonic() - self.alive[0] > 5:
            self.alive = time.monotonic(), actions.running(EXE["antigravity"])
        self.db.poll(self.alive[1])

    def refresh(self):
        self.poll()
        if self.mode in self.view:
            try:
                self.view[self.mode] = self.read(self.mode)
            except (self.err, OSError):     # 读不到就先不提醒，免得橙灯一直亮
                self.view[self.mode] = self.view[self.mode]._replace(waiting=False, pending=False)

    def _all(self, hwnd, kind):
        found = self.uia.ElementFromHandle(hwnd).FindAll(4, self.uia.CreatePropertyCondition(30003, kind))
        return [found.GetElement(i) for i in range(found.Length)]

    def _poke(self, hwnd):
        """第一次读时网页还没打开无障碍信息，叫它打开。"""
        if time.monotonic() - self.poked < 5:
            return
        self.poked = time.monotonic()

        @actions.ENUM
        def cb(c, _):
            buf = C.create_unicode_buffer(64)
            actions.u32.GetClassNameW(c, buf, 64)
            if "RenderWidget" in buf.value:
                actions.u32.SendMessageTimeoutW(c, 0x3D, 0, C.c_ssize_t(-25), 2, 300, None)
                self.uia.ElementFromHandle(c).FindAll(4, self.uia.CreateTrueCondition())
            return True
        actions.u32.EnumChildWindows(hwnd, cb, 0)

    def links(self, app, hwnd):
        """侧栏里的会话，从上到下。"""
        out = []
        for x in self._all(hwnd, LINK):
            name, cls = x.CurrentName or "", x.CurrentClassName or ""
            if app == "claude" and "kr-link" in cls or app == "antigravity" and "agy-button-custom" in cls \
                    and name.strip().lower() not in NOT_CHAT:
                out.append((name, x))
        return out

    def _window(self, app):
        hwnd = actions._window(EXE[app])
        if not hwnd:
            raise Failed(f"{NAMES[app]} 没有打开")
        return hwnd

    def read(self, app):
        hwnd = actions._window(EXE[app])
        if not hwnd:
            return View()
        items = self.links(app, hwnd)
        if not items:
            self._poke(hwnd)
            return View()
        titles = [n for n, _ in items]
        now = current_index(app, titles, actions.title(hwnd))
        front = actions.is_front(EXE[app])
        if app == "antigravity":
            lights = [self.db.light(t, seen=front and i == now) for i, t in enumerate(titles)]
            waiting = now is not None and lights[now] == WAIT
            pending = now is not None and self.db.pending(titles[now])
        else:
            pending = self._pair(hwnd) is not None
            self.asked = (self.asked or time.monotonic()) if pending else None
            waiting = pending and time.monotonic() - self.asked >= HOLD
            lights = [WAIT if waiting and i == now else IDLE for i in range(len(titles))]
        return View(tuple(titles[:8]), now, tuple(lights[:8]), waiting, pending)

    def _pair(self, hwnd):
        """Claude 屏幕上的「允许一次」和「拒绝」。两种都正好一个才算，多个时分不清，不处理。
        自动批准的模式下不会出现这两个按钮；已经点过、正在处理的是灰色，也不算。"""
        names = [((b.CurrentName or "").strip(), b) for b in self._all(hwnd, BUTTON)]
        yes, no = ([b for n, b in names if x.match(n) and b.CurrentIsEnabled] for x in (ALLOW, DENY))
        return (yes[0], no[0]) if len(yes) == 1 and len(no) == 1 else None

    # ---- 做 ----
    def _invoke(self, el):
        p = el.GetCurrentPattern(10000)
        if not p:
            raise Failed("这个按钮现在不能按")
        p.QueryInterface(self.mod.IUIAutomationInvokePattern).Invoke()

    def _press(self, app, combo):
        if not actions.is_front(EXE[app]) or not actions.press(combo):
            raise Failed(f"{NAMES[app]} 不在前台，按键没有发出")

    def act(self, app, what, arg=None):
        """返回要提示的文字，不需要提示时返回空。"""
        hwnd = self._window(app)
        exe = EXE[app]
        if what in ("send", "approve", "deny"):         # 要先看清楚再按的，不自动切窗口
            if not actions.is_front(exe):
                raise Failed(f"这里不是 {NAMES[app]}。要在这个软件里发送，请按「强制发送」" if what == "send"
                             else f"请先切到 {NAMES[app]} 窗口，确认内容后再按")
        elif not actions.bring_front(app=exe):
            raise Failed(f"没能切到 {NAMES[app]} 窗口")
        if what == "front":
            return ""
        if what in ("jump", "step"):
            items = self.links(app, hwnd)
            if not items:
                self._poke(hwnd)
                raise Failed(f"没读到 {NAMES[app]} 的会话列表，请打开侧栏后再按一次")
            if what == "step":
                now = current_index(app, [n for n, _ in items], actions.title(hwnd))
                if now is None and app == "antigravity":
                    self._press(app, "alt+down" if arg > 0 else "alt+up")
                    return ""
                arg = 0 if now is None else (now + arg) % len(items)
            if arg >= len(items):
                raise Failed("这一格没有会话")
            self._invoke(items[arg][1])
            return items[arg][0][:24]
        if what == "new":
            self._press(app, "ctrl+n")
        elif what == "text":
            if not actions.type_text(arg, exe):
                raise Failed("文字没有填进去")
        elif what == "send":
            if self.read(app).pending:
                raise Failed("有请求等待批准，请先处理")
            self._press(app, "enter")
        elif what == "stop":
            self._stop(app, hwnd)
        elif what == "voice":
            if app == "antigravity":
                self._press(app, "ctrl+m")
            else:
                hit = [b for b in self._all(hwnd, BUTTON) if DICTATE.search(b.CurrentName or "")]
                if not hit:
                    raise Failed("没找到 Claude 的听写按钮")
                self._invoke(hit[-1])
        elif what in ("approve", "deny"):
            self.poll()
            if not self.read(app).pending:
                raise Failed("现在没有等待批准的请求")
            if app == "antigravity":
                self._press(app, "alt+enter" if what == "approve" else "alt+shift+backspace")
            else:
                pair = self._pair(hwnd)
                if not pair:
                    raise Failed("按钮刚刚变了，没有按")
                self._invoke(pair[what == "deny"])
            return "已批准" if what == "approve" else "已拒绝"
        return ""

    def _stop(self, app, hwnd):
        for b in self._all(hwnd, BUTTON):
            if "agy-stop-button" in (b.CurrentClassName or "") or app == "claude" and STOP.match((b.CurrentName or "").strip()):
                return self._invoke(b)
        if app == "claude":
            return self._press(app, "esc")
        raise Failed("Antigravity 现在没有在运行")
