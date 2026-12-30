# -*- coding: utf-8 -*-
"""对 Codex（ChatGPT 桌面版）做动作：跳会话、调到前台、发快捷键、打字。"""
import ctypes as C
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes as W
from pathlib import Path
from xml.sax.saxutils import escape

u32 = C.WinDLL("user32", use_last_error=True)
k32 = C.WinDLL("kernel32", use_last_error=True)
adv = C.WinDLL("advapi32", use_last_error=True)
APP = "chatgpt.exe"
VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "esc": 0x1B,
      "tab": 0x09, "pageup": 0x21, "pagedown": 0x22, "[": 0xDB, "]": 0xDD, "`": 0xC0}
VK.update({"space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
           "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "-": 0xBD, "=": 0xBB, "\\": 0xDC, ";": 0xBA,
           "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, **{f"f{i}": 0x6F + i for i in range(1, 25)}})
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}


class KEYBDINPUT(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class _U(C.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _U)]


class THROTTLE(C.Structure):
    _fields_ = [("version", W.ULONG), ("control", W.ULONG), ("state", W.ULONG)]


def fine_timer():
    """让 Windows 按 1 毫秒计时，画灯的间隔才均匀。看不见窗口的程序默认会被放宽到十几毫秒，所以还要说明不接受放宽。"""
    C.WinDLL("winmm").timeBeginPeriod(1)
    k32.GetCurrentProcess.restype = W.HANDLE
    k32.SetProcessInformation.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    t = THROTTLE(1, 1 | 4, 0)               # 1 不降低运行速度，4 不放宽计时
    k32.SetProcessInformation(k32.GetCurrentProcess(), 4, C.byref(t), C.sizeof(t))


def calm():
    """连上灯板后，本程序会被提到「实时」优先级，比鼠标键盘还优先，电脑忙时会拖累别的软件。发现了就改成「高于普通」。"""
    me = k32.GetCurrentProcess()
    if k32.GetPriorityClass(me) == 0x100:
        k32.SetPriorityClass(me, 0x8000)
        return True


k32.GetCurrentProcess.restype = W.HANDLE
k32.GetPriorityClass.argtypes, k32.SetPriorityClass.argtypes = [W.HANDLE], [W.HANDLE, W.DWORD]
ENUM = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
u32.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
u32.GetForegroundWindow.restype = W.HWND
for _f in ("SetForegroundWindow", "IsIconic", "IsWindowVisible", "GetWindowTextLengthW"):
    getattr(u32, _f).argtypes = [W.HWND]
u32.ShowWindow.argtypes = [W.HWND, C.c_int]
u32.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
u32.EnumWindows.argtypes = [ENUM, W.LPARAM]
u32.EnumChildWindows.argtypes = [W.HWND, ENUM, W.LPARAM]
u32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
u32.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
u32.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, C.c_size_t, C.c_ssize_t, W.UINT, W.UINT, C.c_void_p]
k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
k32.OpenProcess.restype = W.HANDLE
k32.CloseHandle.argtypes = [W.HANDLE]
k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
adv.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)]
adv.GetTokenInformation.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
adv.GetSidSubAuthorityCount.argtypes = [C.c_void_p]
adv.GetSidSubAuthorityCount.restype = C.POINTER(C.c_ubyte)
adv.GetSidSubAuthority.argtypes = [C.c_void_p, W.DWORD]
adv.GetSidSubAuthority.restype = C.POINTER(W.DWORD)
adv.OpenSCManagerW.argtypes, adv.OpenSCManagerW.restype = [W.LPCWSTR, W.LPCWSTR, W.DWORD], W.HANDLE
adv.OpenServiceW.argtypes, adv.OpenServiceW.restype = [W.HANDLE, W.LPCWSTR, W.DWORD], W.HANDLE
adv.QueryServiceStatusEx.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
adv.CloseServiceHandle.argtypes = [W.HANDLE]
DESKTOP = {"progman", "workerw", "shell_traywnd", "shell_secondarytraywnd"}
MIC = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
MIC_NAME = {"windows": "microsoftwindows.client.", "codex": "openai.codex", "claude": "claude_", "antigravity": "#antigravity.exe"}


def _exe(hwnd):
    pid = W.DWORD()
    u32.GetWindowThreadProcessId(hwnd, C.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    buf, n = C.create_unicode_buffer(1024), W.DWORD(1024)
    ok = k32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n))
    k32.CloseHandle(h)
    return os.path.basename(buf.value).lower() if ok else ""


def front_exe():
    h = u32.GetForegroundWindow()
    return _exe(h) if h else ""


def front_app():
    """正在用的软件。停在桌面、任务栏或本程序的提示窗时返回空。"""
    h, pid, buf = u32.GetForegroundWindow(), W.DWORD(), C.create_unicode_buffer(100)
    if not h:
        return ""
    u32.GetWindowThreadProcessId(h, C.byref(pid))
    u32.GetClassNameW(h, buf, 100)
    return "" if pid.value == os.getpid() or buf.value.lower() in DESKTOP else _exe(h)


def _level(pid):
    """程序的权限级别：普通 0x2000，管理员 0x3000。不让看的，权限一定比我们高。"""
    h, token, n, buf = k32.OpenProcess(0x1000, False, pid), W.HANDLE(), W.DWORD(), C.create_string_buffer(256)
    ok = h and adv.OpenProcessToken(h, 8, C.byref(token)) and adv.GetTokenInformation(token, 25, buf, 256, C.byref(n))
    for x in (token.value, h):
        if x:
            k32.CloseHandle(x)
    if not ok:
        return 0x4000
    sid = C.cast(buf, C.POINTER(C.c_void_p))[0]
    return adv.GetSidSubAuthority(sid, adv.GetSidSubAuthorityCount(sid)[0] - 1)[0]


def blocked(hwnd=None):
    """前台软件以管理员身份运行、本程序不是时，Windows 会丢掉我们发的按键，而且不报错。"""
    pid = W.DWORD()
    u32.GetWindowThreadProcessId(hwnd or u32.GetForegroundWindow(), C.byref(pid))
    return bool(pid.value) and _level(pid.value) > _level(os.getpid())


def mic(who):
    """这个软件用麦克风的情况：(最近一次开始的时间, 此刻是不是在用)，看 Windows 自己的记录。没有记录时返回 (0, None)。"""
    last, now = 0, None
    for path in (MIC, MIC + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    name = winreg.EnumKey(root, i)
                    if MIC_NAME[who] in name.lower():
                        with winreg.OpenKey(root, name) as k:
                            start, stop = (winreg.QueryValueEx(k, "LastUsedTime" + x)[0] for x in ("Start", "Stop"))
                        last, now = max(last, start), bool(now or start and not stop)
        except OSError:
            pass
    return last, now


def mic_on(who):
    return mic(who)[1]


def midi_pid():
    """Windows MIDI 服务的进程编号，没有运行时是 0。编号变了说明服务重启过。"""
    st, n = (W.DWORD * 9)(), W.DWORD()
    m = adv.OpenSCManagerW(None, None, 1)
    s = m and adv.OpenServiceW(m, "midisrv", 4)
    ok = s and adv.QueryServiceStatusEx(s, 0, st, C.sizeof(st), C.byref(n))
    for x in (s, m):
        if x:
            adv.CloseServiceHandle(x)
    return st[7] if ok else 0


def reset_midi():
    """结束死锁的 Windows MIDI 服务，它会自己重新开始。灯板占着它时，要等拔下 USB 才真正结束。需要管理员权限。"""
    subprocess.run(["taskkill", "/f", "/im", "midisrv.exe"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def is_admin():
    return _level(os.getpid()) >= 0x3000


# ---- 开机自动启动：登记一条 Windows 计划任务，登录后用管理员权限运行，不弹确认 ----
MAIN = Path(__file__).resolve().parent / "main.py"
TASK, TASKS = "LaunchpadConsole", Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "Tasks"
TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>登录 Windows 后自动启动 Launchpad 控制台</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId><Delay>PT5S</Delay></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType>
    <RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>5</Priority></Settings>
  <Actions Context="Author"><Exec><Command>{python}</Command><Arguments>"{main}" --replace</Arguments>
    <WorkingDirectory>{folder}</WorkingDirectory></Exec></Actions>
</Task>"""


def _task(*args):
    return subprocess.run(["schtasks", *args, "/tn", TASK], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def autostart():
    """开机自动启动打开了没有。程序换过文件夹、任务指着旧地方的不算。"""
    try:                            # 直接读任务文件，快，安全软件也不会拦；没有权限读时才问 schtasks
        text = (TASKS / TASK).read_text("utf-16")
    except FileNotFoundError:
        return False
    except (OSError, UnicodeError):
        text = _task("/query", "/xml").stdout.decode("oem", "replace")
    return escape(str(MAIN)).lower() in text.lower() and "<Enabled>false" not in text


def set_autostart(on):
    """需要管理员权限。"""
    if not on:
        return _task("/delete", "/f").returncode == 0
    python = Path(sys.executable).with_name("pythonw.exe")
    user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
    text = TASK_XML.format(**{k: escape(str(v)) for k, v in dict(
        user=user, python=python if python.exists() else sys.executable, main=MAIN, folder=MAIN.parent).items()})
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "task.xml"
        f.write_text(text, "utf-16")
        return _task("/create", "/xml", str(f), "/f").returncode == 0


def flip_autostart():
    """打开或关掉。返回现在的样子，没改成返回 None。没有管理员权限时 Windows 会弹一次确认，要等用户点完。"""
    want = not autostart()
    if is_admin():
        return want if set_autostart(want) else None
    run = C.windll.shell32.ShellExecuteW
    if run(None, "runas", sys.executable, f'"{MAIN}" --autostart {"on" if want else "off"}', None, 0) > 32:
        for _ in range(30):
            if autostart() == want:
                return want
            time.sleep(.1)


def run_autostart():
    """马上运行那条任务，用管理员权限启动控制台，不弹确认。"""
    return autostart() and _task("/run").returncode == 0


def start(value):
    """打开网址或程序。本程序有管理员权限时交给资源管理器去开，免得打开的软件也变成管理员。"""
    if is_admin():
        path = (shutil.which(value) or value).replace('"', "")
        subprocess.Popen(f'explorer.exe "{path}"')          # 一定要引号，否则网址里有 = 时打不开
    else:
        os.startfile(value)


def is_front(app=APP):
    return front_exe() == app


def title(hwnd):
    buf = C.create_unicode_buffer(400)
    u32.GetWindowTextW(hwnd, buf, 400)
    return buf.value


def _window(app=APP):
    found = []

    @ENUM
    def cb(h, _):
        if u32.IsWindowVisible(h) and u32.GetWindowTextLengthW(h) and _exe(h) == app:
            found.append(h)
            return False
        return True
    u32.EnumWindows(cb, 0)
    return found[0] if found else None


def running(app):
    """程序在不在运行，缩到托盘、窗口藏起来也算。"""
    found = []

    @ENUM
    def cb(h, _):
        if _exe(h) == app:
            found.append(h)
            return False
        return True
    if not _window(app):
        u32.EnumWindows(cb, 0)
        return bool(found)
    return True


def _keys(seq):
    arr = (INPUT * len(seq))()
    for i, (vk, scan, flags) in enumerate(seq):
        arr[i].type = 1
        arr[i].u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return u32.SendInput(len(seq), arr, C.sizeof(INPUT)) == len(seq)


def press(combo):
    """例如 'ctrl+shift+g'。发不进前台软件时返回 False。"""
    if blocked():
        return False
    vks = [VK.get(k) or ord(k.upper()) for k in combo.split("+")]
    ext = [1 if v in EXTENDED else 0 for v in vks]
    down = [(v, 0, e) for v, e in zip(vks, ext)]
    return _keys(down + [(v, 0, e | 2) for v, e in reversed(list(zip(vks, ext)))])


def bring_front(wait=0.6, app=APP):
    if is_front(app):
        return True
    h = _window(app)
    if not h:
        return False
    if u32.IsIconic(h):
        u32.ShowWindow(h, 9)
    _keys([(0xE8, 0, 0), (0xE8, 0, 2)])     # 空按键：让 Windows 允许本程序切换前台窗口
    u32.SetForegroundWindow(h)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if is_front(app):
            return True
        time.sleep(0.02)
    return False


def to_codex(combo):
    """只在 Codex 真的在前台时才发，避免按键落到别的窗口。"""
    return bring_front() and press(combo)


def type_text(text, app=APP):
    """直接输入文字，不动剪贴板，不自动发送。"""
    if not bring_front(app=app):
        return False
    units = " ".join(text.split()).encode("utf-16-le")
    seq = []
    for i in range(0, len(units), 2):
        c = int.from_bytes(units[i:i + 2], "little")
        seq += [(0, c, 4), (0, c, 6)]
    return _keys(seq) if seq else False


def open_thread(sid):
    if not re.fullmatch(r"[0-9A-Za-z_-]{8,80}", sid):
        return False
    try:
        start(f"codex://threads/{sid}")
        return True
    except OSError:
        return False


def open_target(value):
    """打开网址、文件、文件夹或程序。"""
    try:
        start(value)
        return True
    except OSError:
        return False
