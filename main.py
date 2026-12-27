# -*- coding: utf-8 -*-
"""Launchpad AI 控制台（Codex 版）主程序。
python main.py          运行
python main.py --demo   只演示会话灯和壁纸，不连 Codex
python main.py --quit   让正在运行的控制台退出
python main.py --admin  改用管理员权限运行（Windows 会弹出确认），管理员软件也能收到按键

每个键的功能在 data/keymap.json 里，用「网页设置.bat」修改，保存后自动生效。
"""
import colorsys
import ctypes
import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path

import actions
import apps
import effort
import keymap
import wallpaper as wp
from approvals import Approvals
from codex_watch import DONE, ERROR, IDLE, SLOTS, UNKNOWN, WAIT, WORK, Watcher, auto_review
from overlay import Overlay
from pad import OFF, REST, Link, Pad, rgb

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CONFIG = {
    "port": 23401,
    "approval_wait": 60,
    "brightness": 80,
    "voice_key": "ctrl+shift+d",
    "wallpaper_brightness": 0.6,
    "wallpaper_alert": True,
}
LOGO = 99
LAMPS = [r * 10 + c for r in range(9, 0, -1) for c in range(1, 10)]     # 左上到右下，含标志灯
BRIGHTS = [20, 50, 80, 127]
SPEEDS = [.25, .5, 1, 1.5, 2, 3]
ORDER = ["low", "medium", "high", "xhigh", "ultra"]
SESSION = range(81, 89)
CODEX = {"prev_session": "ctrl+shift+tab", "next_session": "ctrl+tab", "new_session": "ctrl+n", "stop": "esc"}
COLOR = {IDLE: (70, 70, 70), WORK: (0, 34, 127), DONE: (0, 120, 24), WAIT: (127, 56, 0),
         ERROR: (127, 0, 0), UNKNOWN: (0, 8, 40)}
TAP = .4                # 语音键按下短于这个时间算短按
APPS = {exe: app for app, exe in apps.EXE.items()}


BLOCKED = "当前软件是以管理员身份运行的，Windows 不让按键传进去。\n请把它完全退出、再普通打开，或者双击「管理员启动.cmd」。"
SPINNING = ("Windows 语音输入一直在转圈，没有打开麦克风。\n请双击「修复系统语音.bat」，并检查网络和代理。")
SPIN = 8                # 发出 Win+H 后这么久还没打开麦克风，就算卡住
BREATH = 2.0            # 按下切换键后呼吸多少秒


def app_light(app, color, base, t):
    """切换键、系统语音键按下后 t 秒的灯光：从壁纸渐亮再渐暗，共两次，首尾都和壁纸接上。"""
    if app == "antigravity":
        full = tuple(round(c * 127) for c in colorsys.hsv_to_rgb(t / BREATH % 1, 1, 1))
    else:
        full = wp.led(color)[1:]
    k = math.sin(math.pi * t * 2 / BREATH) ** 2
    return rgb(*(round(v) for v in wp.mix(base[1:], full, k)))


class Remote:
    """Claude / Antigravity 窗口里的一个批准请求。看不到命令是否危险，所以一律按 1 秒。"""
    danger = False

    def __init__(self, app):
        self.app = app


STUCK = 20              # 批准后这么久没动静就提醒


def state_light(state, now, bright=True):
    """会话灯。bright=False 用于不是当前会话的格子，亮度更低。"""
    if state is None:
        return OFF
    k = 1.0 if bright else (.2 if state == IDLE else .4)
    if state == WAIT:
        k = 1.0 if now % .8 < .5 else .06
    elif state == WORK:
        k *= .3 + .7 * (.5 + .5 * math.sin(now * math.tau / 1.8))
    return rgb(*(round(c * k) for c in COLOR[state]))


def load_config():
    path = ROOT / "config.json"
    cfg = dict(CONFIG)
    try:
        saved = json.loads(path.read_text("utf-8-sig"))
        cfg.update(saved)
    except FileNotFoundError:
        saved = {}
    except ValueError as e:
        logging.error("config.json 格式有误，使用默认设置：%s", e)
        return cfg
    if set(CONFIG) - set(saved):        # 补上新增的设置项
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
    return cfg


class App:
    def __init__(self, cfg, pad, watcher, approvals, root, store=None, keyfile=None, desk=None):
        self.cfg, self.pad, self.watcher, self.approvals, self.root = cfg, pad, watcher, approvals, root
        self.overlay = Overlay(root, self.decide)
        self.desk = desk or apps.Desk(start=False)
        self.mode = "codex"         # 当前控制哪个软件，跟随前台窗口
        self.focus = None           # 用户点选要处理的会话
        self.hold = None            # (请求, 开始时间)
        self.effort = effort.Setter()
        self.target = None          # 正在切换到的强度键
        self.keyfile, self.keystamp = keyfile, None
        self.keys = keymap.defaults()
        self.missing = set()        # (模型, 档位)：滑块上没有的
        self.voice = None           # 听写：None 没开，时间=正按着，"on"=短按后持续
        self.spin = None            # 等 Windows 语音输入打开麦克风：(截止时间, 之前最后一次使用的时间)
        self.voice_to, self.voice_at = None, 0.0        # 说给谁：某个 AI 软件或 "windows"；开始时间
        self.last = None            # 最近跳转的会话
        self.stuck = None           # (会话, 截止时间, 批准时的记录时间)
        self.breath = {}            # 切换键：编号 -> 按下的时间
        self.blink = {}             # 按键反馈：编号 -> (灯光, 截止时间)
        self.next = {"open": 0.0, "list": 0.0, "poll": 0.0, "draw": 0.0, "keys": 0.0, "app": 0.0}
        self.was_online = False
        self.service, self.lost = actions.midi_pid(), 0     # 连上灯板时 MIDI 服务的编号；服务换过后连不上的次数
        self.restart = lambda: None
        self.jam = 0                # 灯板连续卡住的次数，每 2 秒数一次
        self.hit = (0, 0)           # (第几次按, 编号)，网页用来显示按下的键
        self.store, self.storestamp = store, None       # 壁纸和亮度
        self.look = wp.load_look(store or Path("-"), cfg["brightness"])

        self.pad.brightness(self.look["brightness"])
        self.phase, self.phase_at = 0.0, None            # 壁纸自己的时钟，变速时画面不跳

    # ---- 主循环 ----
    def tick(self):
        now = time.monotonic()
        if now >= self.next["open"]:
            self.next["open"] = now + 2
            self._device()
        if now >= self.next["list"]:
            self.next["list"] = now + 3
            self.watcher.refresh()
        if now >= self.next["poll"]:
            self.next["poll"] = now + 0.4
            self.watcher.poll()
        if now >= self.next["keys"]:
            self.next["keys"] = now + 0.5
            self._reload()
            if self.voice == "on" and now > self.voice_at + 4 and actions.mic_on(self.voice_to) is False:
                self.voice = None           # 听写已经自己停了，或在软件里用鼠标停的
            if self.spin and now > self.spin[0]:
                if actions.mic("windows")[0] == self.spin[1]:
                    logging.warning("Windows 语音输入 %s 秒内没有打开麦克风", SPIN)
                    self.overlay.toast(SPINNING, 8000)
                self.spin = None
        if now >= self.next["app"]:
            self.next["app"] = now + 0.2
            self.set_mode(APPS.get(actions.front_exe()))
        self._requests(now)
        while not self.pad.events.empty():
            num, down, _ = self.pad.events.get()
            self.next["draw"] = 0
            if down:
                self.hit = (self.hit[0] + 1, num)
            try:
                self.key(num, down, now)
            except Exception:
                logging.exception("按键 %s 出错", num)
        self._holding(now)
        self._stuck()
        self._effort()
        self._desk()
        if now >= self.next["draw"]:
            self.next["draw"] = now + 0.045         # 约每秒 20 帧
            self.pad.show(self.frame(now))

    def _device(self):
        if self.pad.stuck:
            self.jam += 1
            if self.jam == 2 or self.jam % 150 == 0:    # 刚从睡眠醒来会误判一次，所以数到 2；之后每 5 分钟再试一次
                logging.warning("灯板卡住：%s", self.pad.error)
                admin = actions.is_admin()
                if admin:                   # 只拔插不够，死锁的服务也要结束
                    threading.Thread(target=actions.reset_midi, daemon=True).start()
                if self.jam == 2:           # 一直留在屏幕上，恢复了才收起；用户点掉就不再弹
                    self.overlay.pin("Launchpad 卡住了：Windows 的 MIDI 服务没有答复。\n" + (
                        "请把 USB 线拔下，等 3 秒再插回，会自动恢复。" if admin else "请双击「修复灯板.bat」，按里面的提示做。")
                        + "\n恢复后这条提示会自己消失，点一下可以先关掉。")
        else:
            self.jam = 0
        if self.pad.online != self.was_online:
            self.was_online = self.pad.online
            self.hold, self.voice = None, None
            if self.pad.online:
                self.service, self.lost = actions.midi_pid(), 0
                self.overlay.unpin()
            logging.info("Launchpad %s", "已连接" if self.pad.online else "已断开：" + self.pad.error)
            self.overlay.toast("Launchpad 已连接" if self.pad.online else "Launchpad 已断开")
        if not self.pad.online and not self.pad.stuck and actions.midi_pid() not in (0, self.service):
            self.lost += 1                  # 服务重启后，运行中的程序拿着旧连接，只有自己也重启才能连上
            if self.lost == 3:
                logging.info("MIDI 服务重启过，控制台跟着重启")
                self.restart()

    def _reload(self):
        """网页设置保存后自动换上新配置。正按着键时先不换。"""
        try:
            stamp = self.store.stat().st_mtime_ns if self.store else None
        except OSError:
            stamp = None
        if stamp != self.storestamp:
            self.storestamp = stamp
            self.look = wp.load_look(self.store, self.cfg["brightness"])
            self.pad.brightness(self.look["brightness"])
        if not self.keyfile or self.hold or self.voice not in (None, "on"):
            return
        try:
            stamp = self.keyfile.stat().st_mtime_ns
        except OSError:
            stamp = 0
        if stamp == self.keystamp:
            return
        first, self.keystamp = self.keystamp is None, stamp
        try:
            self.keys = keymap.load(self.keyfile)
            if not first and not self.approvals.viewers:    # 开着设置网页时不用再提示
                self.overlay.toast("按键设置已更新", 1500)
        except (OSError, ValueError, TypeError) as e:
            logging.error("按键设置读取失败，继续用原来的：%s", e)
            self.overlay.toast(f"按键设置有误，继续用原来的：{e}", 5000)

    def snapshot(self):
        """设备上此刻真正的灯光，给设置网页用（在别的线程里调用，只读）。"""
        shown = dict(self.pad.shown)
        return {"on": self.pad.online, "stuck": self.pad.stuck, "b": self.look["brightness"], "wall": self.look["wallpaper"],
                "split": self.look["split"], "apps": dict(self.look["apps"]),
                "speed": self.look["speed"], "app": self.mode, "hit": self.hit, "admin": actions.is_admin(),
                "hex": "".join("%02x%02x%02x" % shown.get(n, OFF)[1:] for n in LAMPS)}

    # ---- 切换软件 ----
    def set_mode(self, app):
        if app and app != self.mode and not self.hold and self.voice in (None, "on"):
            self.mode = self.desk.mode = app
            self.voice = None
            self.overlay.toast(f"现在控制：{apps.NAMES[app]}", 1200)

    def view(self):
        return self.desk.view.get(self.mode)

    def _desk(self):
        """后台操作的结果。"""
        while self.desk.results:
            num, ok, text = self.desk.results.pop(0)
            if num in self.breath:
                if not ok:                  # 没调出来：不呼吸，改闪红
                    del self.breath[num]
                    self.flash_key(num, False)
            elif num:
                self.flash_key(num, ok)
            if text:
                self.overlay.toast(text, 1500 if ok else 3500)

    def other(self, num, kind, arg, value, down, now):
        """当前软件是 Claude / Antigravity 时的按键。返回 True 表示已处理。"""
        app, view = self.mode, self.view()
        send = lambda what, a=None: self.desk.do(app, what, a, num)
        if kind == "approve":
            if not down:
                self.hold = None
            elif view.pending:
                self.hold = (Remote(app), now)
            else:
                self.overlay.toast("现在没有等待批准的请求")
        elif not down:
            return kind in ("session", "send", "stop")
        elif kind == "session":
            send("jump", int(arg) - 1)
        elif kind in ("prev_session", "next_session"):
            send("step", 1 if kind == "next_session" else -1)
        elif kind == "new_session":
            send("new")
        elif kind == "text":
            send("text", value)
        elif kind in ("deny", "send", "stop"):
            if kind == "send":
                self.voice = None
            send(kind)
        elif kind == "effort":
            self.overlay.toast(f"推理强度键只支持 Codex，{apps.NAMES[app]} 请在窗口里选")
        else:
            return False
        return True

    # ---- 审批 ----
    def auto(self, data):
        """会话开着「帮我批准」时交还给 Codex 自己审，不弹提示窗（在别的线程里调用）。判断不了就照常弹。"""
        try:
            sid = str(data.get("session_id") or "")
            s = self.watcher.get(sid)
            path = data.get("transcript_path") or s and s.path
            if path and auto_review(path):
                logging.info("交给 Codex 自己审（帮我批准）会话=%s 工具=%s", sid, data.get("tool_name"))
                return True
        except Exception as e:
            logging.warning("看不出会话是不是「帮我批准」，照常提示：%r", e)
        return False

    def current(self):
        todo = self.approvals.pending()
        return next((r for r in todo if r.session == self.focus), todo[0] if todo else None)

    def _title(self, req):
        s = self.watcher.get(req.session)
        return (s.title if s else Path(req.cwd).name or "Codex")[:40]

    def _requests(self, now):
        todo = self.approvals.pending()
        for s in self.watcher.slots:
            if s:
                s.waiting = any(r.session == s.id for r in todo)
        req = self.current()
        left = max(0, int(self.approvals.wait - (now - req.born))) if req else 0
        self.overlay.show(req, self._title(req) if req else "", len(todo) - 1, left)

    def decide(self, req, result):
        if req.done.is_set():
            return
        s = self.watcher.get(req.session)
        req.finish(result)
        logging.info("审批 %s 会话=%s 工具=%s 危险=%s 用时=%.1f秒", result, req.session, req.tool, req.danger,
                     time.monotonic() - req.born)
        self.hold = self.focus = None
        if result == "none":
            self.jump(req.session)
        elif s:
            self.stuck = (s, time.monotonic() + STUCK, s.moved)

    def _progress(self, now):
        if isinstance(self.hold[0], Remote):
            return now - self.hold[1]
        return (now - self.hold[1]) / (1.5 if self.hold[0].danger else 0.5)

    def _holding(self, now):
        if not self.hold:
            return
        req = self.hold[0]
        if isinstance(req, Remote):
            if self.mode != req.app or not self.view().pending:
                self.hold = None
            elif self._progress(now) >= 1:
                self.hold = None
                self.desk.do(req.app, "approve")
            return
        if req.done.is_set() or not self.overlay.showing(req) or req is not self.current():
            self.hold = None
        elif self._progress(now) >= 1:
            self.decide(req, "allow")

    def _stuck(self):
        """批准后 Codex 迟迟没动静就告诉用户。"""
        if not self.stuck:
            return
        s, end, moved = self.stuck
        if s.moved != moved or s.waiting:
            self.stuck = None
        elif time.monotonic() > end:
            self.stuck = None
            logging.warning("批准后 %s 秒没有动静 会话=%s", STUCK, s.id)
            self.overlay.toast(f"已批准「{s.title[:20]}」，但 Codex {STUCK} 秒没有新动静。\n"
                               "可能是命令本身很慢，也可能被别的程序卡住了。", 8000)

    # ---- 按键 ----
    def flash_key(self, num, ok):
        self.blink[num] = (rgb(127, 127, 127) if ok else rgb(127, 0, 0), time.monotonic() + 0.25)

    def active(self):
        """当前会话：最近跳转的；没有就取最近更新的。"""
        s = self.watcher.get(self.last) if self.last else None
        return s or max((x for x in self.watcher.slots if x), key=lambda x: x.updated, default=None)

    def jump(self, sid):
        s = self.watcher.get(sid)
        ok = actions.open_thread(sid)
        if s and ok:
            s.seen()
        self.last = sid
        return ok

    def do(self, num, combo, name):
        ok = actions.to_codex(combo)
        self.flash_key(num, ok)
        if not ok:
            self.overlay.toast(f"{name}：没有找到 Codex 窗口，按键没有发出")
        return ok

    def switch_wall(self, step):
        ids, cur, split = self.look["enabled"], wp.wall_of(self.look, self.mode), self.look["split"]
        if cur in ids:
            cur = ids[(ids.index(cur) + step) % len(ids)]
        else:                               # 当前壁纸不在切换列表里
            cur = ids[0 if step > 0 else -1]
        if split:
            self.look["apps"][self.mode] = cur
        else:
            self.look["wallpaper"] = cur
        self.overlay.toast(f"{apps.NAMES[self.mode] + ' ' if split else ''}壁纸：{wp.BY_ID[cur][1]}", 1200)
        self.save()

    def switch_bright(self):
        now = self.look["brightness"]
        now = self.look["brightness"] = next((b for b in BRIGHTS if b > now), BRIGHTS[0])
        self.pad.brightness(now)
        self.overlay.toast(f"亮度：{BRIGHTS.index(now) + 1} / {len(BRIGHTS)}", 1200)
        self.save()

    def switch_speed(self):
        now = self.look["speed"]
        now = self.look["speed"] = next((s for s in SPEEDS if s > now), SPEEDS[0])
        self.overlay.toast(f"壁纸速度：{now:g} 倍", 1200)
        self.save()

    def save(self):
        if self.store:
            wp.save_look(self.store, self.look)
            self.storestamp = self.store.stat().st_mtime_ns

    def _speak_to(self):
        """AI 软件用自带的听写，别的软件用 Windows 语音输入，停在桌面时给上一次控制的 AI 软件。"""
        exe = actions.front_app()
        return APPS.get(exe) or ("windows" if exe else self.mode)

    def _dictate(self, who, num):
        """开始和结束发的是同一个键。没发出去时闪红、说明原因，返回 False。"""
        if who in ("claude", "antigravity"):
            self.desk.do(who, "voice", None, num)
            return True
        ok = actions.press("win+h") if who == "windows" else actions.to_codex(self.cfg["voice_key"])
        if who == "windows":
            last, on = actions.mic(who)
            self.spin = None if self.spin or on or not ok else (time.monotonic() + SPIN, last)     # 再按一次是关闭
        if not ok:
            self.failed(num, "语音输入没有打开，请再按一次" if who == "windows" else "语音：没有找到 Codex 窗口")
        return ok

    def _enter(self, num, now, req):
        """不管在哪个软件都按回车。唯一不发的情况：眼前的 AI 软件正等批准，这时回车会变成批准。"""
        app = APPS.get(actions.front_exe())
        if app == "codex" and req or app in ("claude", "antigravity") and self.desk.view.get(app).pending:
            return self.failed(num, "有请求等待批准，请先处理")
        if actions.press("enter"):
            self.breath[num] = now
        else:
            self.failed(num, "回车没有发出，请再按一次")

    def failed(self, num, text):
        self.flash_key(num, False)
        self.overlay.toast(BLOCKED if actions.blocked() else text, 6000 if actions.blocked() else 3000)

    def _voice(self, num, down, now):
        """听写是开关：短按开始、再按结束；按住说话则松开就结束。"""
        if down:
            who = self._speak_to()
            if self.voice and self.voice_to != who and actions.mic_on(self.voice_to):
                who = self.voice_to         # 一边说一边看别的窗口：结束正在说的那个
            ending = self.voice and self.voice_to == who or actions.mic_on(who)
            self.voice, self.voice_to = None, who
            if self._dictate(who, num) and not ending:
                self.voice = self.voice_at = now
        elif self.voice and self.voice != "on":
            if now - self.voice < TAP:
                self.voice = "on"
                self.overlay.toast("听写中，说完再按一次语音键", 1500)
            else:
                self.voice = None
                self._dictate(self.voice_to, num)

    def key(self, num, down, now):
        k = self.keys.get(num)
        if not k:
            return
        action, value = k["action"], k["value"]
        name = k["label"] or keymap.ACTIONS[action][0]
        req = self.current()
        kind, _, arg = action.partition(":")
        if kind == "app":
            if down:
                self.breath[num] = now
                self.desk.do(arg, "front", None, num)
            return
        if kind == "sys_voice":             # 不管当前是哪个软件，都发给正在打字的地方
            if down:
                self.breath[num] = now
                if not self._dictate("windows", num):
                    del self.breath[num]
            return
        if kind == "voice":
            return self._voice(num, down, now)
        if kind == "force_send":
            if down:
                self._enter(num, now, req)
            return
        # Codex 的批准请求有自己的提示窗，批准和拒绝优先给它
        if self.mode != "codex" and not (req and kind in ("approve", "deny")) \
                and self.other(num, kind, arg, value, down, now):
            return
        if action == "approve":
            if not down:
                self.hold = None
            elif req and self.overlay.showing(req):
                self.hold = (req, now)
            else:
                self.overlay.toast("现在没有等待批准的请求")
        elif down:
            self.act(num, action, value, name, req)

    def act(self, num, action, value, name, req):
        """短按类功能。"""
        kind, _, arg = action.partition(":")
        if kind == "deny":
            if req and self.overlay.showing(req):
                self.decide(req, "deny")
        elif kind == "session":
            s = self.watcher.slots[int(arg) - 1]
            if s is None:
                self.do(num, CODEX["new_session"], "新会话")
            else:
                if s.waiting:
                    self.focus = s.id       # 切换到它的请求
                self.jump(s.id)
        elif kind == "find_waiting":
            s = next((x for want in (WAIT, ERROR, DONE) for x in self.watcher.slots if x and x.light == want), None)
            if s is None:
                return self.overlay.toast("没有需要你处理的会话")
            if s.waiting:
                self.focus = s.id
            self.jump(s.id)
        elif kind in ("wall_prev", "wall_next"):
            self.switch_wall(1 if kind == "wall_next" else -1)
        elif kind == "brightness":
            self.switch_bright()
        elif kind == "speed":
            self.switch_speed()
        elif kind == "effort":
            self.target = num
            self.effort.request(arg)
        elif kind == "open":
            ok = actions.open_target(value)
            self.flash_key(num, ok)
            if not ok:
                self.overlay.toast(f"{name}：打不开 {value[:80]}")
        elif kind == "text":
            ok = actions.type_text(value)
            self.flash_key(num, ok)
            if not ok:
                self.overlay.toast(f"{name}：没有找到 Codex 窗口")
        elif req and (kind in ("send", "stop")
                      or kind.startswith("shortcut") and value.split("+")[-1] in ("enter", "esc")):
            # Codex 里回车=批准、Esc=拒绝，所以有审批时不发
            self.overlay.toast("有请求等待批准，请先处理")
        elif kind == "send":
            if actions.is_front():
                self.voice = None
                self.flash_key(num, actions.press("enter"))
            else:
                self.flash_key(num, False)
                self.overlay.toast("这里不是 Codex。要在这个软件里发送，请按「强制发送」")
        elif kind == "shortcut_any":
            ok = actions.press(value)
            self.flash_key(num, ok)
            if not ok:
                self.failed(num, f"{name}：按键没有发出")
        elif kind == "shortcut":
            self.do(num, value, name)
        elif kind in CODEX:
            if self.do(num, CODEX[kind], name) and kind != "stop":
                self.last = None            # 不知道切到了哪个，等记录更新

    def _effort(self):
        """处理强度切换的结果。"""
        while self.effort.results:
            level, out = self.effort.results.pop(0)
            num = next((n for n, k in self.keys.items() if k["action"] == "effort:" + level), LOGO)
            title = keymap.EFFORT[level]
            act = self.active()
            if isinstance(out, Exception):
                logging.warning("强度 %s 没切成：%r", level, out)
                self.flash_key(num, False)
                known = isinstance(out, effort.Failed)
                self.overlay.toast(f"推理强度「{title}」：{out if known else 'Codex 界面没有响应，请再按一次'}")
                if known and "没有这一档" in str(out) and act:
                    self.missing.add((act.model, level))
            else:
                self.flash_key(num, True)
                self.overlay.toast(f"推理强度：{out}", 1500)
                if act:
                    act.effort = level
        if not self.effort.busy:
            self.target = None

    # ---- 灯光 ----
    def _wall(self, now, req):
        if self.phase_at is not None:
            self.phase += max(0, now - self.phase_at) * self.look["speed"]
        self.phase_at = now
        if self.hold:                       # 按住批准：绿色从下往上填满
            level = 7 * (1 - self._progress(now))
            return wp.cells(lambda x, y: rgb(0, 110, 20) if y >= level - .5 else rgb(0, 6, 1))
        if (req or self.mode != "codex" and self.view().waiting) and self.cfg["wallpaper_alert"]:
            k = .12 + .5 * (.5 + .5 * math.sin(now * math.tau / 1.6))
            color = (127, 0, 0) if req and req.danger else (127, 50, 0)
            light = rgb(*(round(c * k) for c in color))
            return wp.cells(lambda x, y: light)
        return wp.render(wp.wall_of(self.look, self.mode), self.phase, self.cfg["wallpaper_brightness"])

    def frame(self, now):
        req, act = self.current(), self.active()
        view = None if self.mode == "codex" else self.view()
        ask = req or view and view.waiting
        wall = self._wall(now, req)
        level = ORDER.index(act.effort) if act and act.effort in ORDER else -1
        known = self.watcher.levels(act.model) if act else None
        f = {}
        for n, k in self.keys.items():
            kind, _, arg = k["action"].partition(":")
            if kind == "wall":
                f[n] = wall.get(n, OFF)
                continue
            if kind in ("app", "sys_voice", "force_send"):
                base = wall.get(n, OFF)
                past = now - self.breath.get(n, -9)
                if past >= BREATH:
                    self.breath.pop(n, None)
                    f[n] = base
                else:
                    f[n] = app_light(arg, keymap.rgb255(k["color"] or "#ffffff"), base, max(0, past))
                continue
            if kind == "session" and view:
                i = int(arg) - 1
                f[n] = state_light(view.lights[i], now, i == view.current) if i < len(view.lights) else OFF
                continue
            if kind == "session":
                s = self.watcher.slots[int(arg) - 1]
                f[n] = state_light(s and s.light, now, s is act)
                continue
            if kind == "none" or not k["color"]:
                f[n] = OFF
                continue
            dim = .85
            if kind == "approve" and self.hold:
                f[n] = rgb(127, 127, 127)
                continue
            if kind in ("approve", "deny"):
                dim = 1 if ask else .2
            elif kind == "send":
                dim = .06 if (view.waiting if view else req) else .85
            elif kind == "voice":
                dim = 1 if self.voice else .4
            elif kind == "effort":
                gone = view or known and arg not in known or act and (act.model, arg) in self.missing
                dim = 0 if gone else 1 if ORDER.index(arg) <= level else .1
            f[n] = wp.led(keymap.rgb255(k["color"]), dim)
        if self.target:
            f[self.target] = rgb(*(int(c * (.3 + .7 * (now % .4 < .2))) for c in (127, 127, 127)))
        for n, (light, end) in list(self.blink.items()):
            if now > end:
                del self.blink[n]
            else:
                f[n] = light
        states = [s.light for s in self.watcher.slots if s] + self.desk.db.lights() + [WAIT] * bool(ask)
        top = next((x for x in (WAIT, ERROR, WORK, DONE) if x in states), None)
        f[LOGO] = state_light(top, now) if top else rgb(24, 11, 5)
        return f


def ask_quit():
    try:
        run = json.loads((DATA / "runtime.json").read_text("utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{run['port']}/quit", data=b"{}",
                                     headers={"X-Token": run["token"]})
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3).read()
        print("已通知控制台退出")
        return True
    except Exception as e:
        print("控制台没有在运行：", e)


def demo():
    pad = Pad()
    if not pad.open():
        raise SystemExit(pad.error)
    states = [IDLE, WORK, DONE, WAIT, ERROR, UNKNOWN, IDLE, None]
    try:
        end = time.monotonic() + 24
        while (now := time.monotonic()) < end:
            f = wp.render(wp.WALLS[int((end - now) // 4) % len(wp.WALLS)][0], now, .6)
            f.update({n: state_light(s, now) for n, s in zip(SESSION, states)})
            pad.show(f)
            time.sleep(.045)
    finally:
        pad.close()


def main():
    DATA.mkdir(exist_ok=True)
    if "--quit" in sys.argv:
        return ask_quit()
    if "--demo" in sys.argv:
        return demo()
    if "--admin" in sys.argv:           # 点「否」就什么都不变，原来的控制台继续运行
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'"{ROOT / "main.py"}" --replace', None, 1)
        return
    if "--replace" in sys.argv and ask_quit():
        end = time.monotonic() + 10
        while (DATA / "runtime.json").exists() and time.monotonic() < end:     # 等旧的完全退出
            time.sleep(.1)
    log = DATA / "log.txt"
    rest = REST - (time.time() - log.stat().st_mtime) if log.exists() else 0     # 退出时最后写一行日志
    logging.basicConfig(filename=log, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    try:
        approvals = Approvals(cfg["port"], cfg["approval_wait"])
    except OSError as e:
        logging.error("端口 %s 打不开，可能已经在运行：%s", cfg["port"], e)
        raise SystemExit("控制台已经在运行，或端口被占用")
    (DATA / "runtime.json").write_text(json.dumps(
        {"port": approvals.port, "token": approvals.token, "wait": approvals.wait}), "utf-8")
    if 0 < rest <= REST:
        time.sleep(rest)
    root = tk.Tk()
    root.withdraw()
    pad = Link()
    app = App(cfg, pad, Watcher(DATA / "slots.json"), approvals, root, DATA / "look.json", keymap.FILE, apps.Desk())
    approvals.lights, approvals.auto = app.snapshot, app.auto
    app.restart = lambda: subprocess.Popen([sys.executable, str(ROOT / "main.py"), "--replace"], close_fds=True)
    logging.info("启动%s", "（管理员）" if actions.is_admin() else "")

    def loop():
        if approvals.quit.is_set():
            return root.quit()
        try:
            app.tick()
        except Exception:
            logging.exception("主循环出错")
        root.after(15, loop)

    try:
        root.after(0, loop)
        root.mainloop()
    finally:
        approvals.close()
        pad.close()
        (DATA / "runtime.json").unlink(missing_ok=True)
        logging.info("退出")
        if pad.stuck:                   # 卡住的线程会拖着程序退不掉
            os._exit(0)


if __name__ == "__main__":
    main()
