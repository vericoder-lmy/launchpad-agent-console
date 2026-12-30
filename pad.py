# -*- coding: utf-8 -*-
"""Launchpad Mini MK3 设备层：只用 Windows 自带的 winmm。断线后可重连。"""
import ctypes as C
import collections
import logging
import queue
import threading
import time
import uuid
from ctypes import wintypes as W

mm = C.WinDLL("winmm")
H, PTR = C.c_void_p, C.c_size_t
HEAD = [0xF0, 0x00, 0x20, 0x29, 0x02, 0x0D]
REST = 4                # 关掉连接后隔这么多秒再连。接得太快（0.3 秒）时 Windows 的 MIDI 服务卡死过
MISSES = 4              # USB 还在、端口列表里却没有灯板：连续这么多次（每次隔 2 秒）才重连
SEND = 3                # 发一次灯光最多等这么多秒


class INCAPS(C.Structure):
    _fields_ = [("mid", W.WORD), ("pid", W.WORD), ("ver", W.UINT),
                ("name", W.WCHAR * 32), ("sup", W.DWORD)]


class OUTCAPS(C.Structure):
    _fields_ = [("mid", W.WORD), ("pid", W.WORD), ("ver", W.UINT),
                ("name", W.WCHAR * 32), ("tech", W.WORD), ("voices", W.WORD),
                ("notes", W.WORD), ("mask", W.WORD), ("sup", W.DWORD)]


class HDR(C.Structure):
    _fields_ = [("data", C.c_void_p), ("len", W.DWORD), ("rec", W.DWORD),
                ("user", PTR), ("flags", W.DWORD), ("next", C.c_void_p),
                ("res", PTR), ("off", W.DWORD), ("res2", PTR * 8)]


CB = C.WINFUNCTYPE(None, H, W.UINT, PTR, PTR, PTR)
mm.midiInGetDevCapsW.argtypes = [PTR, C.POINTER(INCAPS), W.UINT]
mm.midiOutGetDevCapsW.argtypes = [PTR, C.POINTER(OUTCAPS), W.UINT]
mm.midiInOpen.argtypes = [C.POINTER(H), W.UINT, CB, PTR, W.DWORD]
mm.midiOutOpen.argtypes = [C.POINTER(H), W.UINT, PTR, PTR, W.DWORD]
for _f in ("midiOutPrepareHeader", "midiOutLongMsg", "midiOutUnprepareHeader"):
    getattr(mm, _f).argtypes = [H, C.POINTER(HDR), W.UINT]
for _f in ("midiInStart", "midiInStop", "midiInReset", "midiInClose",
           "midiOutReset", "midiOutClose"):
    getattr(mm, _f).argtypes = [H]


IN = mm.midiInGetNumDevs, mm.midiInGetDevCapsW, INCAPS
OUT = mm.midiOutGetNumDevs, mm.midiOutGetDevCapsW, OUTCAPS


def _names(count, caps, struct):
    names = []
    for i in range(count()):
        c = struct()
        names.append(c.name if caps(i, C.byref(c), C.sizeof(c)) == 0 else "")
    return names


def _find(names, prefix):
    hits = [(i, n) for i, n in enumerate(names) if "LPMiniMK3" in n]
    # Windows 上第二个接口才是 MIDI 口
    return next((i for i, n in hits if n.startswith(prefix)), hits[-1][0] if hits else None)


def find_ports():
    return _find(_names(*IN), "MIDIIN2"), _find(_names(*OUT), "MIDIOUT2")


class PKEY(C.Structure):
    _fields_ = [("group", C.c_ubyte * 16), ("num", W.ULONG)]


cfg = C.WinDLL("cfgmgr32")
ARRIVED = PKEY((C.c_ubyte * 16)(*uuid.UUID("83da6326-97a6-4088-9453-a1923f573b29").bytes_le), 102)


def arrival():
    """灯板这次插上 USB 的时刻；没插是 0，查不了是 None。不经过 MIDI 服务，服务卡住时也能查。"""
    n, node, kind, size, when = W.ULONG(), W.DWORD(), W.ULONG(), W.ULONG(8), C.c_ulonglong()
    if cfg.CM_Get_Device_ID_List_SizeW(C.byref(n), "USB", 0x101):       # 只列现在插着的
        return None
    buf = C.create_unicode_buffer(n.value)
    if cfg.CM_Get_Device_ID_ListW("USB", buf, n, 0x101):
        return None
    dev = next((d for d in buf[:].split("\0") if "VID_1235&PID_0113\\" in d.upper()), None)
    if not dev:
        return 0
    if cfg.CM_Locate_DevNodeW(C.byref(node), dev, 0) or cfg.CM_Get_DevNode_PropertyW(
            node, C.byref(ARRIVED), C.byref(kind), C.byref(when), C.byref(size), 0):
        return None
    return when.value


# 灯光描述：rgb(...) 常亮，pulse(色号) 呼吸，flash(色号A, 色号B) 闪烁
def rgb(r, g, b):
    return (3, r, g, b)


def pulse(color):
    return (2, color)


def flash(a, b=0):
    return (1, b, a)


OFF = rgb(0, 0, 0)


class Pad:
    def __init__(self):
        self.events = queue.SimpleQueue()   # (编号, 是否按下, 时间)
        self.hin = self.hout = None
        self.shown = {}
        self.error = "未连接"
        self.closed = -REST                 # 上次关掉连接的时刻
        self.seen, self.miss = None, 0      # 连上时灯板的 USB 到达时刻；连续几次没列出灯板
        self._cb = CB(self._on_midi)        # 必须一直持有引用

    @property
    def online(self):
        return self.hout is not None

    def _on_midi(self, _h, msg, _inst, p1, _p2):
        if msg == 0x3C3:                    # MIM_DATA
            status, num, val = p1 & 0xF0, p1 >> 8 & 0xFF, p1 >> 16 & 0xFF
            if status in (0x80, 0x90, 0xB0):
                self.events.put((num, bool(val) and status != 0x80, time.monotonic()))

    def open(self):
        pi, po = find_ports()
        if pi is None or po is None:
            self.error = "没找到设备"
            return False
        hin, hout = H(), H()
        code = mm.midiOutOpen(C.byref(hout), po, 0, 0, 0)
        if code:
            self.error = f"端口被占用（{code}）"
            return False
        code = mm.midiInOpen(C.byref(hin), pi, self._cb, 0, 0x30000)
        if code:
            mm.midiOutClose(hout)
            self.closed = time.monotonic()
            self.error = f"端口被占用（{code}）"
            return False
        self.hin, self.hout = hin, hout
        mm.midiInStart(hin)
        self.shown = {}
        self.error = ""
        self.seen, self.miss = arrival(), 0
        ok = self._send(HEAD + [0x0E, 1, 0xF7])     # Programmer 模式
        time.sleep(0.05)
        return ok

    def _send(self, data):
        if not self.online:
            return False
        buf = C.create_string_buffer(bytes(data), len(data))
        h = HDR(data=C.cast(buf, C.c_void_p), len=len(data))
        size = C.sizeof(h)
        code = mm.midiOutPrepareHeader(self.hout, C.byref(h), size)
        if not code:
            code = mm.midiOutLongMsg(self.hout, C.byref(h), size)
            end = time.monotonic() + SEND
            while not code and not h.flags & 1 and time.monotonic() < end:
                time.sleep(0.001)
            if not code and not h.flags & 1:
                code = -1
                mm.midiOutReset(self.hout)          # 让驱动归还缓冲区
            mm.midiOutUnprepareHeader(self.hout, C.byref(h), size)
        if code:
            self.error = f"发送后 {SEND} 秒没有回音" if code == -1 else f"发送失败（{code}）"
            logging.warning("%s，关掉连接", self.error)
            self.close(restore=False)
            return False
        return True

    def show(self, frame):
        """frame: {编号: 灯光}。只发送有变化的灯。"""
        body, changed = [], {}
        for num, light in frame.items():
            if self.shown.get(num) != light:
                changed[num] = light
                body += [light[0], num, *light[1:]]
        if changed and self._send(HEAD + [0x03] + body + [0xF7]):
            self.shown.update(changed)

    def brightness(self, value):
        self._send(HEAD + [0x08, max(0, min(127, value)), 0xF7])

    def check(self):
        """连接还能用就返回空，要重连时返回原因。Windows 偶尔会有一会儿不列出灯板，其实还能用，这时不急着断开。"""
        seen = arrival()
        if seen == 0:
            return "USB 已拔下"
        if seen and self.seen and seen != self.seen:
            return "USB 重新插过"
        if None not in find_ports():
            if self.miss:
                logging.info("Windows 又列出灯板了，之前有 %s 次没列出", self.miss)
            self.miss = 0
            return ""
        self.miss += 1
        if self.miss == 1:
            logging.warning("Windows 没有列出灯板，但 USB 还插着，先不断开。输入口 %s，输出口 %s", _names(*IN), _names(*OUT))
        return f"Windows 连续 {self.miss} 次没有列出灯板" if self.miss >= MISSES else ""

    def close(self, restore=True):
        if restore and self.online:
            self._send(HEAD + [0x0E, 0, 0xF7])      # 回到 Live 模式
        hin, hout, self.hin, self.hout = self.hin, self.hout, None, None
        if hin:
            mm.midiInStop(hin)
            mm.midiInReset(hin)
            mm.midiInClose(hin)
        if hout:
            mm.midiOutClose(hout)
        if hin or hout:
            self.closed = time.monotonic()


class Link:
    """在单独的线程里和灯板通信。Windows 的 MIDI 服务偶尔会卡死，一直不答复，要结束这个服务并拔插 USB 才能好；
    这时主程序照常运行，可以提醒用户，插回后自动恢复。"""
    STUCK = 5               # 一次操作超过这么多秒算卡住

    def __init__(self, pad=None):
        self.pad = pad or Pad()
        self.events = self.pad.events
        self.frame, self.light = {}, None       # 最新要显示的灯、要设的亮度
        self.pace = collections.deque(maxlen=400)       # 最近每一帧：(灯板收完的时刻, 发送用了几秒)，检查卡不卡用
        self.since, self.doing = None, ""       # 正在等 Windows 答复：从什么时候开始，在做什么
        self.wake, self.quit = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @property
    def stuck(self):
        since = self.since
        return since is not None and time.monotonic() - since > self.STUCK

    @property
    def online(self):
        return self.pad.online and not self.stuck

    @property
    def error(self):
        return f"Windows 的 MIDI 服务没有答复（正在{self.doing}）" if self.stuck else self.pad.error

    @property
    def shown(self):
        return self.pad.shown

    def show(self, frame):
        self.frame = frame
        self.wake.set()

    def brightness(self, value):
        self.light = value
        self.wake.set()

    def close(self):
        self.quit.set()
        self.wake.set()
        self.thread.join(SEND + 1)

    def _do(self, doing, fn, *a):
        self.doing, self.since = doing, time.monotonic()
        return fn(*a)

    def _run(self):
        check, light, last = 0, None, None
        while not self.quit.is_set():
            now = time.monotonic()
            try:
                if now >= check:                # 每 2 秒看一次有没有拔插
                    check = now + 2
                    why = self.pad.online and self._do("查找灯板", self.pad.check)
                    if why:
                        self.pad.error = why
                        self._do("关闭连接", self.pad.close, False)
                    elif not self.pad.online and now - self.pad.closed >= REST and self._do("打开连接", self.pad.open):
                        light = None
                if self.pad.online:
                    if self.light is not None and light != self.light:
                        light = self.light
                        self._do("设置亮度", self.pad.brightness, light)
                    frame, begin = self.frame, time.perf_counter()
                    self._do("发送灯光", self.pad.show, frame)
                    if frame is not last:
                        done, last = time.perf_counter(), frame
                        self.pace.append((round(done, 5), round(done - begin, 5)))
            except Exception:
                logging.exception("和灯板通信出错")
            self.since = None
            self.wake.wait(.5)
            self.wake.clear()
        self.pad.close()
