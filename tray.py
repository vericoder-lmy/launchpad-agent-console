# -*- coding: utf-8 -*-
"""任务栏右下角的托盘图标：左键打开设置网页，右键是菜单。
在自己的线程里运行，不影响灯的节拍。点了什么放进 events，由主程序去做。
"""
import ctypes as C
import logging
import queue
import threading
import time
from ctypes import wintypes as W
from pathlib import Path

import actions

ASSETS = Path(__file__).parent / "assets"
NAME = "Launchpad 控制台"
MENU = (("open", "打开设置网页"), ("board", "灯板显示三家总览"), None, ("check", "自检"), ("restart", "重启控制台"), ("auto", "开机自动启动"), None,
        ("quit", "退出"))
APPS = {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"}
ID = 0x4C50                                     # Windows 按它记住图标放在哪里，不要改
CALL, TELL = 0x8001, 0x8002                     # 鼠标点了图标；说明文字变了
PROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

u32 = C.WinDLL("user32", use_last_error=True)
sh = C.WinDLL("shell32", use_last_error=True)
k32 = C.WinDLL("kernel32", use_last_error=True)


class CLASS(C.Structure):
    _fields_ = [("style", W.UINT), ("proc", PROC), ("x1", C.c_int), ("x2", C.c_int), ("inst", W.HINSTANCE), ("icon", W.HICON),
                ("cursor", W.HANDLE), ("brush", W.HBRUSH), ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]


class ICON(C.Structure):
    _fields_ = [("size", W.DWORD), ("hwnd", W.HWND), ("id", W.UINT), ("flags", W.UINT), ("call", W.UINT), ("icon", W.HICON),
                ("tip", W.WCHAR * 128), ("state", W.DWORD), ("mask", W.DWORD), ("info", W.WCHAR * 256), ("version", W.UINT),
                ("title", W.WCHAR * 64), ("kind", W.DWORD), ("guid", C.c_byte * 16), ("balloon", W.HICON)]


for f, res, *args in (
        (k32.GetModuleHandleW, W.HMODULE, W.LPCWSTR), (u32.RegisterClassW, W.ATOM, C.POINTER(CLASS)),
        (u32.UnregisterClassW, W.BOOL, W.LPCWSTR, W.HINSTANCE), (u32.DestroyWindow, W.BOOL, W.HWND),
        (u32.CreateWindowExW, W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int,
         W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID),
        (u32.DefWindowProcW, C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM),
        (u32.PostMessageW, W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM), (u32.SetTimer, W.WPARAM, W.HWND, W.WPARAM, W.UINT, W.LPVOID),
        (u32.GetMessageW, C.c_int, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT), (u32.KillTimer, W.BOOL, W.HWND, W.WPARAM),
        (u32.DispatchMessageW, C.c_ssize_t, C.POINTER(W.MSG)), (u32.SetForegroundWindow, W.BOOL, W.HWND),
        (u32.LoadImageW, W.HANDLE, W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT), (u32.DestroyIcon, W.BOOL, W.HICON),
        (u32.CreatePopupMenu, W.HMENU), (u32.DestroyMenu, W.BOOL, W.HMENU), (u32.SetMenuDefaultItem, W.BOOL, W.HMENU, W.UINT, W.UINT),
        (u32.AppendMenuW, W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR), (u32.GetCursorPos, W.BOOL, C.POINTER(W.POINT)),
        (u32.TrackPopupMenu, C.c_int, W.HMENU, W.UINT, C.c_int, C.c_int, C.c_int, W.HWND, W.LPVOID),
        (u32.ChangeWindowMessageFilterEx, W.BOOL, W.HWND, W.UINT, W.DWORD, W.LPVOID), (u32.GetDpiForWindow, W.UINT, W.HWND),
        (u32.SetThreadDpiAwarenessContext, W.HANDLE, W.HANDLE), (u32.RegisterWindowMessageW, W.UINT, W.LPCWSTR),
        (sh.Shell_NotifyIconW, W.BOOL, W.DWORD, C.POINTER(ICON))):
    f.restype, f.argtypes = res, args


def words(online, stuck, app):
    """鼠标停在图标上时显示的话。"""
    if stuck:
        return "灯板卡住了：把 USB 线拔下，等 3 秒再插回"
    return f"已连接，正在控制 {APPS[app]}" if online else "没有连接灯板"


class Tray(threading.Thread):
    def __init__(self):
        super().__init__(name="tray", daemon=True)
        self.events = queue.SimpleQueue()
        self.board = False                      # 灯板正显示三家总览
        self.now = (False, "正在启动")           # (灯板是否正常, 说明)
        self.hwnd, self.shown, self.last = None, False, 0.0
        self.start()

    def tell(self, ok, text):
        """灯板的状态变了就更新图标和说明。在主程序的线程里调用，不等待。"""
        if (ok, text) != self.now:
            self.now = ok, text
            if self.hwnd:
                u32.PostMessageW(self.hwnd, TELL, 0, 0)

    def close(self):
        if self.hwnd:
            u32.PostMessageW(self.hwnd, 0x10, 0, 0)     # WM_CLOSE
            self.join(1)

    # ---- 下面都在托盘自己的线程里 ----
    def run(self):
        try:
            self._loop()
        except Exception:
            logging.exception("托盘图标出错")

    def _loop(self):
        u32.SetThreadDpiAwarenessContext(C.c_void_p(-4))        # 高分屏上图标和菜单才清晰
        inst, name, proc = k32.GetModuleHandleW(None), "LaunchpadConsoleTray", PROC(self._proc)
        u32.RegisterClassW(C.byref(CLASS(proc=proc, inst=inst, name=name)))
        h = u32.CreateWindowExW(0, name, NAME, 0, 0, 0, 0, 0, None, None, inst, None)
        if not h:
            raise C.WinError(C.get_last_error())
        self.reborn = u32.RegisterWindowMessageW("TaskbarCreated")      # 资源管理器重启后要重新放一次
        for msg in (CALL, self.reborn):
            u32.ChangeWindowMessageFilterEx(h, msg, 1, None)            # 有管理员权限时也收得到
        size = round(16 * u32.GetDpiForWindow(h) / 96)
        self.icons = [u32.LoadImageW(None, str(ASSETS / f), 1, size, size, 0x10) for f in ("tray_off.ico", "tray.ico")]
        self.hwnd = h
        self._icon()
        msg = W.MSG()
        while u32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
            u32.DispatchMessageW(C.byref(msg))
        u32.UnregisterClassW(name, inst)

    def _icon(self, action=None):
        """放上图标或更新它。开机时任务栏可能还没准备好，过 3 秒再试。"""
        ok, text = self.now
        d = ICON(size=C.sizeof(ICON), hwnd=self.hwnd, id=ID, flags=7, call=CALL, icon=self.icons[bool(ok)], tip=f"{NAME}\n{text}"[:127])
        self.shown = bool(sh.Shell_NotifyIconW((1 if self.shown else 0) if action is None else action, C.byref(d)))
        if action is None and not self.shown:
            u32.SetTimer(self.hwnd, 1, 3000, None)

    def menu(self):
        m = u32.CreatePopupMenu()
        u32.AppendMenuW(m, 2, 0, self.now[1])                   # 第一行是状态，灰色不能点
        u32.AppendMenuW(m, 0x800, 0, None)
        for i, item in enumerate(MENU, 1):
            on = item and (item[0] == "auto" and actions.autostart() or item[0] == "board" and self.board)
            tick = 8 if on else 0                               # 打开了就打勾
            u32.AppendMenuW(m, tick if item else 0x800, i if item else 0, item and item[1])
        u32.SetMenuDefaultItem(m, 1, 0)
        return m

    def _choose(self):
        m, p = self.menu(), W.POINT()
        u32.GetCursorPos(C.byref(p))
        u32.SetForegroundWindow(self.hwnd)                      # 不这样，点别处菜单不会收起
        i = u32.TrackPopupMenu(m, 0x100 | 0x80 | 0x20 | 2, p.x, p.y, 0, self.hwnd, None)
        u32.PostMessageW(self.hwnd, 0, 0, 0)
        u32.DestroyMenu(m)
        what = i and MENU[i - 1][0]
        if what == "auto":                                      # 可能要等用户点确认，所以在这里等，不耽误主程序画灯
            what = {True: "auto_on", False: "auto_off", None: "auto_fail"}[actions.flip_autostart()]
        if what:
            self.events.put(what)

    def _proc(self, h, msg, w, l):
        try:
            if msg == CALL and l == 0x202 and time.monotonic() - self.last > 1:     # 左键。双击只算一次
                self.last = time.monotonic()
                self.events.put("open")
            elif msg == CALL and l == 0x205:                    # 右键
                self._choose()
            elif msg == TELL and self.shown:
                self._icon()
            elif msg == 0x113:                                  # 再试一次
                u32.KillTimer(h, 1)
                self._icon()
            elif msg == getattr(self, "reborn", None):
                self.shown = False
                self._icon()
            elif msg == 0x10:
                self._icon(2)
                self.hwnd = None
                u32.DestroyWindow(h)
                for x in self.icons:
                    u32.DestroyIcon(x)
                u32.PostQuitMessage(0)
                return 0
        except Exception:
            logging.exception("托盘图标出错")
        return u32.DefWindowProcW(h, msg, w, l)
