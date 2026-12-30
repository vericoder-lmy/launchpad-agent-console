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
from tray import Tray, words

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
FRAME = 1 / 40          # 每隔这么久画一帧
AUTO = {"auto_on": "开机自动启动：已打开。\n下次登录 Windows 后自动运行，不弹确认。", "auto_off": "开机自动启动：已关掉。",
        "auto_fail": "没有改成。如果弹出了 Windows 的确认，要点「是」；\n火绒这类安全软件也会拦住，先允许 schtasks.exe 再试。"}
FOLLOW = ("app", "overview", "sys_voice", "force_send")      # 平时跟随壁纸、按下才呼吸的键
LEAVE = 1.0             # 总览里按住「三家总览」键多少秒回到壁纸
PEEK = 2.5              # 在网页里给某个状态选了壁纸，先在灯板上显示多少秒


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


def work_light(seat, now, bright=True):
    """干活中的会话灯：青、蓝、紫、粉之间渐变。每格的快慢和起点都不同，几格一起亮也不会同步。
    不用绿、橙、红，免得看成做完了、等批准、出错。"""
    a, b = seat * 2.399, seat * .618 % 1        # 每格错开的角度和快慢
    wave = .6 * math.sin(now * (.9 + .5 * b) + a) + .4 * math.sin(now * (1.7 - .6 * b) + a * 2.7)
    breath = .85 + .15 * math.sin(now * (1.3 + .7 * b) + a * 1.9)
    r, g, b = colorsys.hsv_to_rgb(.685 + .185 * wave, 1, 1)
    return rgb(*(round(127 * c * breath * (1 if bright else .55)) for c in (r, g, b)))


def state_light(state, now, bright=True, seat=None):
    """会话灯。bright=False 用于不是当前会话的格子，亮度更低。seat 是第几格，干活中时各走各的颜色；标志灯没有，用蓝色呼吸。"""
    if state is None:
        return OFF
    if state == WORK and seat is not None:
        return work_light(seat, now, bright)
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


class Clock:
    """和 time.monotonic 同一个起点，但精确得多。它在 Windows 上 15.6 毫秒才走一格，拿来画动画会一短一长。"""

    def __init__(self):
        self.gap = 0.0

    def __call__(self):
        now, rough = time.perf_counter() + self.gap, time.monotonic()
        if not -.02 < now - rough < .04:        # 第一次用，或者两个时钟慢慢走偏了
            self.gap += rough - now
            now = rough
        return now


clock = Clock()


class App:
    def __init__(self, cfg, pad, watcher, approvals, root, store=None, keyfile=None, desk=None):
        self.cfg, self.pad, self.watcher, self.approvals, self.root = cfg, pad, watcher, approvals, root
        self.overlay = Overlay(root, self.decide)
        self.desk = desk or apps.Desk(start=False)
        self.mode = "codex"         # 当前控制哪个软件，跟随前台窗口
        self.front = None           # 眼前的窗口是哪个 AI 软件，不是就为空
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
        self.leave = None           # 总览里从什么时候起按着「三家总览」键
        self.breath = {}            # 切换键：编号 -> 按下的时间
        self.blink = {}             # 按键反馈：编号 -> (灯光, 截止时间)
        self.next = {"open": 0.0, "list": 0.0, "poll": 0.0, "draw": 0.0, "keys": 0.0, "app": 0.0}
        self.was_online = False
        self.service, self.lost = actions.midi_pid(), 0     # 连上灯板时 MIDI 服务的编号；服务换过后连不上的次数
        self.restart = lambda: None
        self.page, self.opening = None, threading.Lock()       # 设置网页的后台程序和网址
        self.jam = 0                # 灯板连续卡住的次数，每 2 秒数一次
        self.hit = (0, 0)           # (第几次按, 编号)，网页用来显示按下的键
        self.store, self.storestamp = store, None       # 壁纸和亮度
        self.look = wp.load_look(store or Path("-"), cfg["brightness"])
        self.desk.both = self.board

        self.pad.brightness(self.look["brightness"])
        self.phase, self.phase_at = 0.0, None            # 壁纸自己的时钟，变速时画面不跳
        self.peek = []              # 先看一眼的壁纸：[(编号, 看到什么时候)]

    # ---- 主循环 ----
    def tick(self):
        self.work()
        self.draw()

    def work(self):
        now = clock()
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
            self.front = APPS.get(actions.front_exe())
            self.set_mode(self.front)
            self._noted(now)
        self._requests(now)
        while not self.pad.events.empty():
            num, down, _ = self.pad.events.get()
            if down:
                self.hit = (self.hit[0] + 1, num)
            try:
                self.key(num, down, now)
            except Exception:
                logging.exception("按键 %s 出错", num)
            self.next["draw"] = 0
        self._holding(now)
        self._stuck()
        self._effort()
        self._desk()

    def draw(self):
        """到时间就画一帧，返回可以歇多久。"""
        now = clock()
        if now >= self.next["draw"]:
            due = self.next["draw"] + FRAME         # 按固定的节拍画。晚太多就从现在重新数，不补画
            self.next["draw"] = due if due > now else now + FRAME
            self.pad.show(self.frame(now))
        return max(.001, min(.01, self.next["draw"] - clock()))

    def paint(self, quit):
        """在单独的线程里画灯。电脑忙时，主循环读文件、画提示窗可能要等上一秒，灯不能跟着停。"""
        bad = 0
        while not quit.is_set():
            try:
                wait, bad = self.draw(), 0
            except Exception:           # 可能正好碰上主循环改到一半，下一帧就好；连着出错才是真有问题
                wait, bad = .01, bad + 1
                if bad % 400 == 3:
                    logging.exception("画灯出错")
            time.sleep(wait)

    def _device(self):
        if actions.calm():
            logging.info("优先级从「实时」改成「高于普通」")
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
            old, self.look = self.look, wp.load_look(self.store, self.cfg["brightness"])
            self.desk.both = self.board
            self.pad.brightness(self.look["brightness"])
            now = time.monotonic()
            self.peek = [(w, now + PEEK * i) for i, w in enumerate(wp.changed(old, self.look), 1)] or self.peek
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
                "split": self.look["split"], "board": self.board, "apps": dict(self.look["apps"]), "states": self.look["states"],
                "doing": next(iter(self.doing(time.monotonic())), None),
                "speed": self.look["speed"], "app": self.mode, "hit": self.hit, "admin": actions.is_admin(),
                "hex": "".join("%02x%02x%02x" % shown.get(n, OFF)[1:] for n in LAMPS)}

    # ---- 托盘图标 ----
    def command(self, what):
        """点了托盘图标，或选了菜单里的一项。"""
        if what == "open":
            self.overlay.toast("正在打开设置网页…", 1500)
            threading.Thread(target=self.open_page, daemon=True).start()
        elif what == "board":
            self.flip_board()
        elif what == "check":
            actions.start(str(ROOT / "自检.bat"))
        elif what == "restart":
            self.overlay.toast("正在重启控制台…")
            self.restart()
        elif what == "quit":
            self.approvals.quit.set()
        elif what in AUTO:
            self.overlay.toast(AUTO[what], 4000)

    def open_page(self):
        """在浏览器里打开设置网页。后台程序还开着就用原来的网址，不重复启动。"""
        with self.opening:
            if not self.page or self.page[0].poll() is not None:
                p = subprocess.Popen([sys.executable, str(ROOT / "settings.py"), "--no-browser"], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
                self.page = p, p.stdout.readline().strip()
            if self.page[1]:
                actions.start(self.page[1])
            else:
                logging.error("设置网页没有启动")
                self.page = None

    # ---- 切换软件 ----
    def set_mode(self, app):
        if app and app != self.mode and not self.hold and self.voice in (None, "on"):
            self.mode = self.desk.mode = app
            self.voice = None
            self.overlay.toast(f"现在控制：{apps.NAMES[app]}", 1200)

    def view(self):
        return self.desk.view.get(self.mode)

    def doing(self, now, app=None):
        """一个软件（不写就是当前的）的几个会话正处在哪些状态，最急的排前面。做完和出错至少算 8 秒，之后你看过一次就不再算。"""
        app = app or self.mode
        front = self.front == app
        if app == "codex":
            got = [s.light for s in self.watcher.slots
                   if s and not (s.light in (DONE, ERROR) and (s.noted or front and now - s.at >= apps.SEEN))]
        else:
            got = self.desk.states(app, front)
        return [x for x in (WAIT, ERROR, WORK, DONE) if x in got]

    # ---- 三家总览 ----
    @property
    def board(self):
        """灯板正显示三家总览。和壁纸存在一起，在设置网页、托盘、灯板上都能开关，重启后还记得。"""
        return self.look["board"]

    def flip_board(self):
        self.look["board"] = self.desk.both = not self.board
        self.overlay.toast("三家总览。按住「三家总览」键 1 秒，回到壁纸" if self.board else "回到壁纸", 1200)
        self.save()

    def overview(self, now):
        """每家两排：上排是厂家的颜色，下排是会话的状态。两家之间空一排，不亮。"""
        f, act, req = dict.fromkeys((r * 10 + c for r in range(1, 9) for c in range(1, 9)), OFF), self.active(), self.current()
        for k, app in enumerate(wp.AGENTS):
            if app == "codex":
                seats = [(s.light, s is act) if s else (None, False) for s in self.watcher.slots]
            else:
                view = self.desk.view[app]
                seats = [(x, i == view.current) for i, x in enumerate(view.lights)]
            state = next(iter(self.doing(now, app)), IDLE)
            danger = app == "codex" and bool(req) and req.danger
            alone = state not in [x for x, _ in seats]
            for i in range(8):
                f[81 - 30 * k + i] = wp.led(wp.brand_bar(app, i, state, self.phase, now, danger, alone), self.cfg["wallpaper_brightness"])
            for i, (light, here) in enumerate(seats):
                f[71 - 30 * k + i] = state_light(light, now, here, i)
        return f

    def pick(self, num):
        """总览里按了一格：上排把这家调到前台，下排跳到这个会话，空着的地方没有作用。"""
        k, row = divmod(8 - num // 10, 3)
        app, i = wp.AGENTS[k], num % 10 - 1
        if row == 0:
            self.desk.do(app, "front", None, num)
        if row != 1:
            return
        if app != "codex":
            if i < len(self.desk.view[app].lights):
                self.desk.do(app, "jump", i, num)
        elif self.watcher.slots[i]:
            s = self.watcher.slots[i]
            if s.waiting:
                self.focus = s.id
            self.flash_key(num, self.jump(s.id))

    def _noted(self, now):
        """在 Codex 里看过做完、出错的画面就记下来，切到别的软件时不再冒出来。"""
        if self.front == "codex":
            for s in self.watcher.slots:
                if s and s.state in (DONE, ERROR) and now - s.at >= apps.SEEN:
                    s.noted = True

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
        if self.leave and (not self.board or now - self.leave >= LEAVE):
            if self.board:
                self.flip_board()
            self.leave = None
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

    def slot(self, now, req):
        """灯板上现在是哪一格设置：(软件, 状态)。这个状态没单独选过壁纸时看下一个状态，都没有就是平时的（空）。"""
        if req and wp.own_wall(self.look, "codex", WAIT):
            return "codex", WAIT
        return self.mode, next((s for s in self.doing(now) if wp.own_wall(self.look, self.mode, s)), None)

    def switch_wall(self, step):
        """换的是灯板上正显示的那一格：平时换平时的，正显示「干活中」的就换「干活中」的。"""
        app, state = self.slot(time.monotonic(), self.current())
        ids, cur, split = self.look["enabled"], wp.wall_of(self.look, app, state), self.look["split"]
        if state:                           # 状态壁纸平时不轮到，这时也可以选
            ids = [w[0] for w in wp.WALLS if w[0] in ids or w[0] not in wp.ROUND]
        self.peek = []
        if cur in ids:
            cur = ids[(ids.index(cur) + step) % len(ids)]
        else:                               # 当前壁纸不在切换列表里
            cur = ids[0 if step > 0 else -1]
        if state:
            self.look["states"][app][state] = cur
        elif split:
            self.look["apps"][app] = cur
        else:
            self.look["wallpaper"] = cur
        whose = (apps.NAMES[app] + " " + (f"「{wp.WHEN[state]}」的" if state else "")) if split else ""
        self.overlay.toast(f"{whose}壁纸：{wp.BY_ID[cur][1]}", 1200)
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
        if APPS.get(actions.front_exe()) == "codex" and req or self._asking():
            return self.failed(num, "有请求等待批准，请先处理")
        if actions.press("enter"):
            self.breath[num] = now
        else:
            self.failed(num, "回车没有发出，请再按一次")

    def _asking(self):
        """眼前的 Claude 或 Antigravity 正等批准。"""
        view = self.desk.view.get(APPS.get(actions.front_exe()))
        return bool(view and view.pending)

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
        if self.board and num < 89 and num % 10 < 9:        # 总览里每一格都是会话或厂家，不管原来是什么键
            if kind != "overview":
                if down:
                    self.pick(num)
            elif down:                                      # 这个键按住才回到壁纸，所以松开时才知道是短按
                self.leave = now
            elif self.leave:
                self.leave = None
                self.pick(num)
            return
        if kind == "app":
            if down:
                self.breath[num] = now
                self.desk.do(arg, "front", None, num)
            return
        if kind == "overview":
            if down:
                self.breath[num] = now
                self.flip_board()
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
        elif req and kind in ("send", "stop") or kind.startswith("shortcut") \
                and value.split("+")[-1] in ("enter", "esc") and (req or kind == "shortcut_any" and self._asking()):
            # 等批准时回车=批准、Esc=拒绝，所以有审批时不发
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
        app, state = self.slot(now, req)
        ask = req or self.mode != "codex" and self.view().waiting
        if ask and self.cfg["wallpaper_alert"] and (state != WAIT or req and req.danger):   # 危险命令总是红的
            if not (req and req.danger):
                return wp.render("flash", now, self.cfg["wallpaper_brightness"])
            light = rgb(round(127 * (.12 + .5 * (.5 + .5 * math.sin(now * math.tau / 1.6)))), 0, 0)
            return wp.cells(lambda x, y: light)
        while self.peek and now >= self.peek[0][1]:
            self.peek.pop(0)
        wall = self.peek[0][0] if self.peek else wp.wall_of(self.look, app, state)
        return wp.render(wall, self.phase, self.cfg["wallpaper_brightness"])

    def frame(self, now):
        req, act = self.current(), self.active()
        view = None if self.mode == "codex" else self.view()
        ask = req or view and view.waiting
        wall = self._wall(now, req)
        grid = self.overview(now) if self.board and not self.hold else None      # 按住批准时要看到绿色填满
        level = ORDER.index(act.effort) if act and act.effort in ORDER else -1
        known = self.watcher.levels(act.model) if act else None
        f = {}
        for n, k in self.keys.items():
            kind, _, arg = k["action"].partition(":")
            if grid and n in grid:
                f[n] = grid[n]
                continue
            if kind == "wall":
                f[n] = wall.get(n, OFF)
                continue
            if kind in FOLLOW:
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
                f[n] = state_light(view.lights[i], now, i == view.current, i) if i < len(view.lights) else OFF
                continue
            if kind == "session":
                s = self.watcher.slots[int(arg) - 1]
                f[n] = state_light(s and s.light, now, s is act, int(arg) - 1)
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
                self.blink.pop(n, None)
            else:
                f[n] = light
        states = [s.light for s in self.watcher.slots if s] + self.desk.db.lights() \
            + [WAIT] * bool(ask) + ([view.state] if view else []) + [v.state for v in self.desk.view.values() if self.board]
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
            f.update({n: state_light(s, now, seat=n - 81) for n, s in zip(SESSION, states)})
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
    if "--autostart" in sys.argv:
        return actions.set_autostart("on" in sys.argv)
    if "--admin" in sys.argv:           # 打开过开机自动启动就不用再确认；否则弹出确认，点「否」原来的控制台继续运行
        if actions.run_autostart():
            return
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
    app = App(cfg, pad, Watcher(), approvals, root, DATA / "look.json", keymap.FILE, apps.Desk())
    approvals.lights, approvals.auto, approvals.pace = app.snapshot, app.auto, lambda: list(pad.pace)
    app.restart = lambda: subprocess.Popen([sys.executable, str(ROOT / "main.py"), "--replace"], close_fds=True)
    tray = Tray()
    logging.info("启动%s", "（管理员）" if actions.is_admin() else "")

    actions.fine_timer()            # 不然歇 1 毫秒会变成 15 毫秒，画面一顿一顿
    painter = threading.Thread(target=app.paint, args=(approvals.quit,), daemon=True)
    painter.start()
    try:
        while not approvals.quit.is_set():
            try:
                root.update()
                app.work()
                tray.board = app.board
                tray.tell(pad.online and not pad.stuck, words(pad.online, pad.stuck, app.mode))
                while not tray.events.empty():
                    app.command(tray.events.get())
            except Exception:
                logging.exception("主循环出错")
            time.sleep(.01)
    finally:
        approvals.quit.set()
        painter.join(1)
        tray.close()
        approvals.close()
        pad.close()
        (DATA / "runtime.json").unlink(missing_ok=True)
        logging.info("退出")
        if pad.stuck:                   # 卡住的线程会拖着程序退不掉
            os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:           # 没有窗口，出错了看不见，所以写进日志
        logging.basicConfig(filename=DATA / "log.txt", level=logging.INFO, encoding="utf-8",
                            format="%(asctime)s %(levelname)s %(message)s")
        logging.exception("控制台出错退出")
        raise
