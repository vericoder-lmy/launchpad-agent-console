# -*- coding: utf-8 -*-
"""实测 Claude 桌面版和 Antigravity 的会话切换。会调出窗口，结束后回到原来的会话并最小化。
不发消息、不批准、不开麦克风。 python tools/try_apps.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import actions  # noqa: E402
import apps     # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
desk = apps.Desk()
back = actions.u32.GetForegroundWindow()


def wait(what=None, arg=None):
    if what:
        desk.do(app, what, arg, 1)
        end = time.monotonic() + 6
        while not desk.results and time.monotonic() < end:
            time.sleep(.02)
        _, ok, text = desk.results.pop(0) if desk.results else (0, None, "超时")
        time.sleep(1.6)
        print(f"  {what} {arg}: ok={ok} {text!r} -> {actions.title(hwnd)!r}")
    else:
        time.sleep(3.5)


for app in ("claude", "antigravity"):
    hwnd = actions._window(apps.EXE[app])
    if not hwnd:
        print(app, "没有打开")
        continue
    was = bool(actions.u32.IsIconic(hwnd))
    desk.mode = app
    wait()
    v = desk.view[app]
    print(app, "最小化" if was else "", v)
    start = actions.title(hwnd)
    wait("step", 1)
    wait("step", -1)
    wait("jump", 1)
    if v.current is not None:
        wait("jump", v.current)
    print("  回到原来的会话:", actions.title(hwnd) == start, "当前位置", desk.view[app].current)
    if was:
        actions.u32.ShowWindow(hwnd, 6)
if back:
    actions.u32.SetForegroundWindow(back)
