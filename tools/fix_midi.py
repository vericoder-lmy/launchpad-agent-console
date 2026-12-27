# -*- coding: utf-8 -*-
"""灯板卡住时用。Windows 的 MIDI 服务（midisrv）死锁后，只拔插 USB 不够，还要让这个服务重新开始。
需要管理员权限，会弹出 Windows 确认。双击「修复灯板.bat」运行。"""
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import actions  # noqa: E402
import pad  # noqa: E402
from tools.doctor import limited  # noqa: E402


def pids():
    """服务的进程编号。结束不掉时编号不变。"""
    out = subprocess.run(["tasklist", "/fi", "imagename eq midisrv.exe", "/fo", "csv", "/nh"],
                         capture_output=True, text=True, errors="replace").stdout
    return {line.split('","')[1] for line in out.splitlines() if line.lower().startswith('"midisrv.exe"')}


def wait(ok, secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if ok():
            return True
        time.sleep(1)
    return False


def found():
    return None not in (limited(pad.find_ports, 4) or (None,))


def main():
    old = pids()
    print("正在重启 Windows 的 MIDI 服务……")
    actions.reset_midi()
    if not wait(lambda: not old & pids(), 5):
        print("\n服务被灯板占住了。请现在把灯板的 USB 线拔下来，先不要插回。")
        if not wait(lambda: not old & pids(), 90):
            return print("\n还是没能结束。请重启电脑。")
        print("好了，现在把 USB 线插回去。")
    if wait(found, 15):
        return print("\n修好了，灯板已经能用。控制台会在 20 秒内自动连上。")
    print("\n请把灯板的 USB 线拔下，等 3 秒再插回。")
    print("\n修好了，灯板已经能用。" if wait(found, 60) else "\n还是没有找到灯板。请换一个 USB 口，或重启电脑。")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if not actions.is_admin():
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{Path(__file__).resolve()}"', None, 1)
        print("已打开新窗口，请看新窗口里的提示。" if r > 32 else "没有得到管理员权限，什么都没改。")
    else:
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        main()
        input("\n按回车关闭。")
    sys.stdout.flush()
    os._exit(0)                         # 不等可能卡住的线程
