# -*- coding: utf-8 -*-
"""Claude 桌面版和 Antigravity 的读取与操作（Codex 走 codex_watch / approvals）。

- 会话列表、按钮：读窗口的无障碍信息（最小化时也能读），按名字定位，不靠坐标。
- Antigravity 的运行状态：只读 ~/.gemini/antigravity/conversation_summaries.db。
- 所有操作在一个后台线程里做，结果放进 results，由主程序提示。
"""
import ctypes as C
import logging
import queue
import re
import sqlite3
import sys
import threading
import time
from collections import namedtuple
from pathlib import Path

import actions
from codex_watch import DONE, IDLE, STALE, UNKNOWN, WAIT, WORK

sys.path.insert(0, str(Path(__file__).parent / "vendor"))
EXE = {"codex": "chatgpt.exe", "claude": "claude.exe", "antigravity": "antigravity.exe"}
NAMES = {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"}
AGDB = Path.home() / ".gemini/antigravity/conversation_summaries.db"
LINK, BUTTON = 50005, 50000
NOT_CHAT = {"new conversation", "plugins", "新对话", "新建对话", "插件"}
DICTATE = re.compile(r"dictat|听写", re.I)
# Claude 在回答时，输入框里才有这个按钮。只写着「停止」的可能是停别的东西，不能用来判断它在不在干活
BUSY = re.compile(r"^(stop|停止)\s*(claude(['’]s)?\s*)?(response|reply|generating|回复|响应|回答|生成)", re.I)
STOP = re.compile(r"^(stop|停止)( claude)?$", re.I)
KEYS = r"[\s\W\d]*((ctrl|cmd|enter|return|esc|escape)[\s\W\d]*)*$"         # 按钮名字后面可能带着快捷键
ALLOW = re.compile("^(allow once|允许一次|仅允许一次)" + KEYS, re.I)
DENY = re.compile("^(deny|decline|拒绝)" + KEYS, re.I)
HOLD = 2.0                  # 连续等这么久才亮灯：自动批准时会闪一下等待，那不用用户管
FORGET = 3600               # 离开时还在干活的会话，这么久没再打开就不记了
SEEN = 8.0                  # 做完以后至少显示这么久；之后你正看着它，就算看过了
# 读到的内容：titles 前 8 个会话，current 当前会话的位置，lights 每个会话的状态，
# waiting 当前会话在等批准（要亮灯提醒），pending 此刻有请求（不管等了多久，按批准键就有效），
# state 当前会话的状态（它不在前 8 个里时也有）
View = namedtuple("View", "titles current lights waiting pending state", defaults=((), None, (), False, False, IDLE))


class Failed(Exception):
    pass


def claude_name(window):
    """Claude 的窗口标题 -> 会话名。"""
    return re.sub(r"\s*[—-]\s*Claude$", "", window)


def current_index(app, titles, window):
    """从窗口标题看当前是哪个会话。Antigravity 的标题是「会话 - 项目」，太长会截断。"""
    if app == "claude":
        name = claude_name(window)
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
        self.path, self.rows, self.done = Path(path), [], {}       # done：做完还没看的会话 -> 什么时候做完的
        self.noted = set()      # 做完的画面已经看过的会话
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
                self.done[cid] = now
                self.noted.discard(cid)
            elif not (status or "").endswith("IDLE"):
                self.done.pop(cid, None)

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
        if seen and time.monotonic() - self.done.get(row[0], 0) >= SEEN:
            self.done.pop(row[0], None)
        return DONE if row[0] in self.done else IDLE

    def lights(self):
        return [self.light(r[1]) for r in self.rows if r[1]]

    def news(self, front):
        """和 lights 一样，但用户看着这个软件时已经做完一会儿的不算新消息，之后离开了也不再算。"""
        now = time.monotonic()
        if front:
            self.noted |= {cid for cid, at in list(self.done.items()) if now - at >= SEEN}
        old = {r[1] for r in self.rows if r[0] in self.noted}
        return [IDLE if s == DONE and r[1] in old else s for r in self.rows if r[1] for s in (self.light(r[1]),)]


class Desk:
    """后台线程：定时读当前软件的窗口，并执行按键动作。"""

    def __init__(self, db=None, start=True):
        self.view = {"claude": View(), "antigravity": View()}
        self.db = db or AgDb()
        self.mode = "codex"
        self.both = False           # 灯板在显示三家总览，两个软件都要读
        self.jobs, self.results = queue.Queue(), []
        self.uia = None
        self.poked = 0
        self.asked = None           # Claude 的批准按钮从什么时候开始出现
        self.work = {}              # Claude 在干活的会话 -> 最后一次看到它在干活的时间。离开后还记着，灯才能同时亮几个
        self.ended = None           # Claude 刚做完的会话：(会话, 时间)
        self.here = (None, 0.0)     # Claude 正打开的会话，和打开的时间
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
        for app in self.view:
            if app != self.mode and not self.both:
                continue
            try:
                self.view[app] = self.read(app)
            except (self.err, OSError):     # 读不到就先不提醒，免得橙灯一直亮
                v = self.view[app]
                self.view[app] = v._replace(waiting=False, pending=False, state=IDLE if v.state == WAIT else v.state)

    def states(self, app, front):
        """这个软件里正在发生的事。front：用户正看着它。"""
        return [self.view[app].state] + (self.db.news(front) if app == "antigravity" else [])

    def _claude(self, name, busy, front):
        """Claude 不公开自己的状态，只能看回答时才有的停止按钮：有就是干活中；同一个会话里它消失 2 秒，就是做完了。
        按钮只有正打开的会话才有，所以离开时还在干活的先记着，回来再核对。"""
        now = time.monotonic()
        if self.here[0] != name:
            self.here = name, now
        came = self.here[1]
        if self.ended and self.ended[0] != name:
            self.ended = None
        if busy:
            if now - came > .3:         # 刚切过来时，看到的可能还是上一个会话的按钮，下一次再记
                if name not in self.work:
                    logging.info("Claude 开始干活")
                self.work[name], self.ended = now, None
            return WORK
        if name in self.work:
            if now - max(self.work[name], came) < HOLD:
                return WORK
            del self.work[name]
            self.ended = name, now
            logging.info("Claude 做完了")
        if self.ended and front and now - self.ended[1] >= SEEN:
            self.ended = None
        return DONE if self.ended else IDLE

    def _left(self, name):
        """没打开的 Claude 会话：离开时还在干活就算干活中。10 分钟没再打开，不知道做完没有，算状态不明。"""
        gone = time.monotonic() - self.work.get(name, -FORGET)
        if gone >= FORGET:
            self.work.pop(name, None)
            return IDLE
        return WORK if gone < STALE else UNKNOWN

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
            state = lights[now] if now is not None else IDLE
        else:
            buttons = self._all(hwnd, BUTTON)
            pending = self._pair(hwnd, buttons) is not None
            self.asked = (self.asked or time.monotonic()) if pending else None
            waiting = pending and time.monotonic() - self.asked >= HOLD
            busy = pending or any(BUSY.match((b.CurrentName or "").strip()) for b in buttons)
            name = claude_name(actions.title(hwnd))
            state = self._claude(name, busy, front)
            state = WAIT if waiting else state
            lights = [state if i == now else IDLE if t == name else self._left(t) for i, t in enumerate(titles)]
        return View(tuple(titles[:8]), now, tuple(lights[:8]), waiting, pending, state)

    def _pair(self, hwnd, buttons=None):
        """Claude 屏幕上的「允许一次」和「拒绝」。两种都正好一个才算，多个时分不清，不处理。
        自动批准的模式下不会出现这两个按钮；已经点过、正在处理的是灰色，也不算。"""
        names = [((b.CurrentName or "").strip(), b) for b in (self._all(hwnd, BUTTON) if buttons is None else buttons)]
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
        buttons = self._all(hwnd, BUTTON)
        if app == "claude":         # 先找停止回答的，没有再找只写着「停止」的
            hit = [b for want in (BUSY, STOP) for b in buttons if want.match((b.CurrentName or "").strip())]
        else:
            hit = [b for b in buttons if "agy-stop-button" in (b.CurrentClassName or "")]
        if hit:
            return self._invoke(hit[0])
        if app == "claude":
            return self._press(app, "esc")
        raise Failed("Antigravity 现在没有在运行")
