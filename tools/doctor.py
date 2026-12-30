# -*- coding: utf-8 -*-
"""自检：文件、设备、设置、各软件是不是都正常。只看不改。双击「自检.bat」运行，换电脑后也先跑它。"""
import ast
import json
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FILES = ("actions approvals apps codex_hook codex_watch effort install keymap main overlay pad settings tray wallpaper".split(),
         "web/page.html web/style.css web/lights.js web/page.js web/logos/codex.svg web/logos/claude.svg web/logos/antigravity.svg "
         "web/logos/sys_voice.svg web/logos/force_send.svg web/logos/overview.svg assets/launchpad.webp assets/tray.ico assets/tray_off.ico vendor/comtypes/__init__.py config.json tools/py.cmd".split())
bad = 0


def say(ok, name, text=""):
    """ok: True 正常，False 有问题，None 只是说明"""
    global bad
    bad += ok is False
    print({True: "  正常  ", False: "✗ 有问题 ", None: "  说明  "}[ok], name + ("：" + text if text else ""))


def limited(work, secs=6):
    """Windows 的 MIDI 服务可能卡死不答复，所以限时。超时返回 None。"""
    out = []
    t = threading.Thread(target=lambda: out.append(work()), daemon=True)
    t.start()
    t.join(secs)
    return out[0] if out else None


def pace():
    """灯板最近几秒每秒多少帧，最长隔多久才换一次。"""
    run = json.loads((ROOT / "data" / "runtime.json").read_text("utf-8"))
    req = urllib.request.Request(f"http://127.0.0.1:{run['port']}/pace", headers={"X-Token": run["token"]})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
        at = [t for t, _ in json.load(r)]
    gaps = sorted(b - a for a, b in zip(at, at[1:]))
    return len(gaps) / sum(gaps), gaps[-1] * 1000, sum(g > .05 for g in gaps) / len(gaps) * 100


def lights():
    run = json.loads((ROOT / "data" / "runtime.json").read_text("utf-8"))
    req = urllib.request.Request(f"http://127.0.0.1:{run['port']}/lights", headers={"X-Token": run["token"]})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
        first, seen, end = None, set(), time.monotonic() + 2
        while time.monotonic() < end:
            first = json.loads(r.readline())
            seen.add(first["hex"])
        return first, len(seen)


def online_speech():
    """Windows 语音输入（Win+H）要靠「在线语音识别」。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy") as k:
            on = winreg.QueryValueEx(k, "HasAccepted")[0] == 1
    except OSError:
        on = False
    say(None, "Windows 在线语音识别", "已打开" if on else "没有打开。Windows 语音输入一直转圈时，双击「修复系统语音.bat」")


def hook():
    """Codex 批准插件：装了没有、路径对不对、信任了没有。"""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.exists():
        return say(None, "Codex", "这台电脑没有装 Codex")
    try:
        groups = json.loads((home / "hooks.json").read_text("utf-8-sig"))["hooks"]["PermissionRequest"]
    except (OSError, ValueError, KeyError):
        groups = []
    for i, g in enumerate(groups):
        cmd = next((h["command"] for h in g.get("hooks", []) if "codex_hook.py" in h.get("command", "")), None)
        if cmd:
            miss = [p for p in re.findall(r'"([^"]+)"', cmd) if not Path(p).exists()]
            if miss or str(ROOT).lower() not in cmd.lower():
                return say(False, "Codex 批准插件", "指向别的位置，请运行 python install.py 重新安装")
            conf = (home / "config.toml").read_text("utf-8", "replace") if (home / "config.toml").exists() else ""
            ok = f"permission_request:{i}:0" in conf
            return say(ok, "Codex 批准插件", "已安装并信任" if ok else "装了但没信任，请到 Codex 设置 > Hooks 里信任它")
    say(None, "Codex 批准插件", "没有安装。需要用按键批准时运行 python install.py")


def main():
    print("Launchpad 控制台自检\n")
    say(sys.version_info >= (3, 10), "Python", sys.version.split()[0] + "　" + sys.executable)
    missing = [f for f in [m + ".py" for m in FILES[0]] + FILES[1] if not (ROOT / f).exists()]
    broken = []
    for m in FILES[0]:
        try:
            ast.parse((ROOT / f"{m}.py").read_text("utf-8"))
        except (OSError, SyntaxError) as e:
            broken.append(f"{m}.py {e}")
    say(not missing and not broken, "程序文件", "；".join(["缺少 " + "、".join(missing)] * bool(missing) + broken) or "齐全")
    if missing or broken:
        return
    import actions
    import apps
    import keymap
    import pad
    import settings
    import wallpaper as wp
    try:
        keys = keymap.load()
        say(len(keys) == 80, "按键设置", f"{len(keys)} 个键，其中 {sum(k['action'] not in ('wall', 'none') for k in keys.values())} 个有功能")
        need = {"approve": "批准", "deny": "拒绝", "send": "发送", "stop": "停止"}
        lack = [v for k, v in need.items() if k not in {x["action"] for x in keys.values()}]
        if lack:
            say(None, "没有放到灯板上的常用键", "、".join(lack))
    except (OSError, ValueError, TypeError) as e:
        say(False, "按键设置", f"读不出来：{e}")
    look = wp.load_look(ROOT / "data" / "look.json")
    say(all(len(wp.frames(w[0])) for w in wp.WALLS), "壁纸", f"{len(wp.WALLS)} 款，现在是「{wp.BY_ID[look['wallpaper']][1]}」")
    html = settings.page().decode()
    say("/*JS*/" not in html and "/*CSS*/" not in html and "const LOGOS=" in html, "设置网页", f"{len(html) // 1024} KB")
    try:
        json.loads((ROOT / "config.json").read_text("utf-8-sig"))
        say(True, "config.json")
    except ValueError as e:
        say(False, "config.json", f"格式有误：{e}")

    ports = limited(pad.find_ports)
    if ports is None:
        say(False, "灯板", "Windows 的 MIDI 服务没有答复。双击「修复灯板.bat」")
    else:
        say(None not in ports, "灯板", "已插上" if None not in ports else "没有找到 Launchpad Mini MK3，请检查 USB 线")
    d = {}
    try:
        d, kinds = lights()
        if d["on"]:
            fps, worst, late = pace()
            say(True if fps > 30 and late < 2 else None, "流畅度", f"每秒 {fps:.0f} 帧，最长隔 {worst:.0f} 毫秒")
        say(d["on"], "控制台", f"正在运行，已连接灯板，2 秒内刷新 {kinds} 种画面" if d["on"] else
            "在运行，但灯板卡住了，双击「修复灯板.bat」" if d.get("stuck") else "在运行，但没连上灯板")
    except (OSError, ValueError, KeyError):
        say(None, "控制台", "没有运行，双击「启动.cmd」")
    hook()
    online_speech()
    for app, name in apps.NAMES.items():
        say(None, name, "正在运行" if actions.running(apps.EXE[app]) else "没有运行")
    high = set()

    @actions.ENUM
    def cb(h, _):
        if actions.u32.IsWindowVisible(h) and actions.u32.GetWindowTextLengthW(h) and actions.blocked(h):
            high.add(actions._exe(h) or "看不到名字的程序")
        return True
    actions.u32.EnumWindows(cb, 0)
    say(None, "开机自动启动", "已打开，登录后自动用管理员权限运行" if actions.autostart()
        else "没有打开。右键点任务栏右下角的图标可以打开")
    if d.get("admin"):
        say(None, "控制台权限", "管理员，所有软件都能收到按键")
    elif high:
        say(None, "以管理员身份运行的软件", "、".join(sorted(high)) + "。按键发不进去，要在里面用语音，就把它退出后正常打开，或双击「管理员启动.cmd」")
    print(f"\n{'全部正常。' if not bad else f'有 {bad} 处问题，见上面打 ✗ 的行。'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
    sys.stdout.flush()
    os._exit(1 if bad else 0)           # 不等可能卡住的线程
