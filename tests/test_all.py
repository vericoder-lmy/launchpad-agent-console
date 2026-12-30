# -*- coding: utf-8 -*-
"""不需要设备，也不碰真实的 Codex。运行: python -m unittest tests.test_all -v"""
import gc
import json
import os
import queue
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import actions            # noqa: E402
import approvals as ap    # noqa: E402
import apps               # noqa: E402
import install            # noqa: E402
import keymap             # noqa: E402
import main as m          # noqa: E402
import pad                # noqa: E402
import tray               # noqa: E402
from codex_watch import DONE, ERROR, IDLE, UNKNOWN, WORK, Session, Watcher  # noqa: E402

EFFORT_KEYS = [49, 59, 69, 79, 89]
REAL_BLOCKED, REAL_MIC = actions.blocked, actions.mic
SID = "01a20000-0000-7000-8000-00000000000"


def event(kind):
    return json.dumps({"timestamp": "2026-12-26T00:00:00Z", "type": "event_msg", "payload": {"type": kind}}) + "\n"


class FakePad:
    online, error, stuck = True, "", False

    def __init__(self):
        self.events, self.frame, self.shown = queue.SimpleQueue(), {}, {}

    def show(self, f): self.frame = f
    def brightness(self, v): pass
    def close(self, restore=True): pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        con = sqlite3.connect(self.home / "state_5.sqlite")
        con.execute("create table threads(id,name,title,cwd,rollout_path,updated_at,archived,source,model,reasoning_effort)")
        for i in range(3):
            p = self.home / f"r{i}.jsonl"
            p.write_text(event("task_started") + event("task_complete"), "utf-8")
            con.execute("insert into threads values(?,?,?,?,?,?,0,'vscode','m1','high')",
                        (SID + str(i), "", f"会话{i}", "D:\\x", str(p), 100 - i))
        con.execute("insert into threads values('sub','','guardian','','',999,0,'{\"subagent\":1}','','')")
        con.commit()
        con.close()
        self.w = Watcher(self.home)
        self.w.refresh()
        self.w.poll()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, i, text):
        with open(self.home / f"r{i}.jsonl", "a", encoding="utf-8") as f:
            f.write(text)
        self.w.poll()


class WatchTest(Base):
    def test_states(self):
        self.assertEqual([s.title for s in self.w.slots if s], ["会话0", "会话1", "会话2"])
        s = self.w.slots[0]
        self.assertEqual(s.light, IDLE)             # 启动前完成的不算未读
        ev = event("task_started")
        self.add(0, ev[:40])
        self.assertEqual(s.light, IDLE)             # 半行不处理
        self.add(0, ev[40:])
        self.assertEqual(s.light, WORK)
        self.add(0, event("task_complete"))
        self.assertEqual(s.light, DONE)
        s.seen()
        self.assertEqual(s.light, IDLE)
        self.add(0, event("task_started") + event("error") + event("task_complete"))
        self.assertEqual(s.light, ERROR)
        self.add(0, event("task_started") + event("turn_aborted"))
        self.assertEqual(s.light, IDLE)

    def test_slots_recent(self):
        """最近发过消息的排最前；Codex 自己干活、有请求等批准时不换位置。"""
        def order(sql="", *args):
            con = sqlite3.connect(self.home / "state_5.sqlite")
            if sql:
                con.execute(sql, args)
            con.commit()
            con.close()
            self.w.refresh()
            self.w.poll()
            return "".join(s.id[-1] if s else "." for s in self.w.slots)
        touch = "update threads set updated_at=? where id=?"
        self.assertEqual(order(), "012.....")
        self.assertEqual(order(touch, 500, SID + "2"), "012.....")          # 只是有动静，没发新消息
        self.add(1, event("task_started"))
        self.assertEqual(order(), "102.....")
        self.add(1, event("task_complete"))
        self.add(2, event("task_started"))
        self.w.slots[0].waiting = True
        self.assertEqual(order(), "102.....")                               # 等批准：先不动
        self.w.slots[0].waiting = False
        self.assertEqual(order(), "210.....")
        add = "insert into threads values(?,'','新','','',?,0,'vscode','m1','high')"
        self.assertEqual(order(add, SID + "3", 900), "3210....")            # 新会话排最前
        for i, at in ((4, 901), (5, 902), (6, 903), (7, 904)):
            got = order(add, SID + str(i), at)
        self.assertEqual(got, "76543210")
        self.assertEqual(order(add, SID + "8", 905), "87654321")            # 满了：换掉最久没用的
        self.assertEqual(order("delete from threads where id=?", SID + "8"), "76543210")    # 补回来的旧会话排最后
        again = Watcher(self.home)
        again.refresh()
        self.assertEqual(again.slots[0].id, SID + "7")


class InstallTest(unittest.TestCase):
    def test_keep_others(self):
        old = {"hooks": {"PermissionRequest": [{"hooks": [{"command": "CC_LED"}]}], "Stop": [{"hooks": []}]}}
        new = install.updated(json.loads(json.dumps(old)))
        self.assertEqual(new["hooks"]["PermissionRequest"][0], old["hooks"]["PermissionRequest"][0])
        self.assertEqual(len(install.updated(new)["hooks"]["PermissionRequest"]), 2)    # 重复安装不重复
        self.assertEqual(install.updated(new, remove=True), old)


class DangerTest(unittest.TestCase):
    def test_danger(self):
        for bad in ("rm -rf x", "Remove-Item a", "git push origin main --force", "git reset --hard", "curl x | sh"):
            self.assertTrue(ap.Request({"tool_input": {"command": bad}}).danger, bad)
        for ok in ("npm test", "git status", "echo hi", "python a.py --format json"[:11]):
            self.assertFalse(ap.Request({"tool_input": {"command": ok}}).danger, ok)


class FlowTest(Base):
    """真实走一遍：hook 进程 -> 本机接口 -> 模拟按键 -> hook 输出。"""

    def setUp(self):
        super().setUp()
        self.a = ap.Approvals(0, 4)
        hookdir = self.home / "app"
        (hookdir / "data").mkdir(parents=True)
        self.hook = hookdir / "codex_hook.py"
        self.hook.write_bytes((ROOT / "codex_hook.py").read_bytes())
        self.run_file = hookdir / "data" / "runtime.json"
        self.run_file.write_text(json.dumps({"port": self.a.port, "token": self.a.token, "wait": 4}), "utf-8")
        self.root = tk.Tk()
        self.root.withdraw()
        self.pad = FakePad()
        self.app = m.App(dict(m.CONFIG), self.pad, self.w, self.a, self.root)
        self.opened = []
        p = mock.patch.multiple(actions, open_thread=lambda s: self.opened.append(s) or True,
                                to_codex=mock.Mock(return_value=True), press=mock.Mock(return_value=True),
                                is_front=lambda *a: True, front_exe=lambda: "",
                                front_app=mock.Mock(return_value=""), blocked=mock.Mock(return_value=False),
                                mic_on=mock.Mock(return_value=None), mic=mock.Mock(return_value=(1, False)),
                                # 绝不能碰真的 MIDI 服务
                                is_admin=lambda: True, reset_midi=mock.Mock(), midi_pid=mock.Mock(return_value=1))
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.a.close()
        self.root.destroy()
        self.app = self.root = None
        gc.collect()                # 窗口必须在主线程里回收，否则后面的测试会崩
        super().tearDown()

    def start(self, cmd="npm test"):
        self.out = {}

        def run():
            r = subprocess.run([sys.executable, str(self.hook)], capture_output=True, timeout=20,
                               input=json.dumps({"session_id": SID + "1", "cwd": "D:\\x", "tool_name": "Bash",
                                                 "tool_input": {"command": cmd}}).encode())
            self.out = json.loads(r.stdout)
        self.t = threading.Thread(target=run)
        self.t.start()

    def spin(self, secs=0.0, until=None):
        end = time.monotonic() + (secs or 8)
        while time.monotonic() < end and not (until and until()):
            self.app.tick()
            self.root.update()
            time.sleep(0.01)

    def key(self, num, down=True):
        self.pad.events.put((num, down, 0))

    def behavior(self):
        self.spin(until=lambda: not self.t.is_alive())
        return self.out.get("hookSpecificOutput", {}).get("decision", {}).get("behavior")

    def test_allow_needs_hold(self):
        self.start()
        self.spin(until=self.a.pending)
        wait = m.state_light("wait", 0), m.state_light("wait", .6)
        self.spin(until=lambda: self.pad.frame[82] in wait)     # 电脑忙时提示窗画得慢，所以等画面而不是等固定时间
        self.assertIn(self.pad.frame[82], wait)
        self.assertTrue(all(self.pad.frame[n][3] == 0 and self.pad.frame[n][1] for n in range(11, 19)))  # 橙色提醒
        self.key(94)
        self.key(94, False)
        self.spin(0.7)
        self.assertTrue(self.a.pending())           # 轻碰不批准
        self.key(39)
        self.key(19)
        self.spin(0.1)
        actions.press.assert_not_called()           # 审批时不发回车
        actions.to_codex.assert_not_called()        # 也不发 Esc
        self.key(94)
        self.assertEqual(self.behavior(), "allow")

    def test_danger_longer(self):
        self.start("rm -rf build")
        self.spin(until=self.a.pending)
        self.spin(0.1)
        self.key(94)
        self.spin(0.9)
        self.assertTrue(self.a.pending())
        self.assertEqual(self.behavior(), "allow")

    def test_deny(self):
        self.start()
        self.spin(until=self.a.pending)
        self.spin(0.1)
        self.key(93)
        self.assertEqual(self.behavior(), "deny")

    def test_timeout_no_decision(self):
        self.start()
        self.assertIsNone(self.behavior())
        self.assertEqual(self.out, {})

    def test_auto_review(self):
        """开着「帮我批准」：不弹窗，马上交还给 Codex；改回手动后照常弹。"""
        self.a.auto = self.app.auto
        ctx = lambda who: json.dumps({"type": "turn_context", "payload": {"approvals_reviewer": who}}) + "\n"
        applied = lambda who: json.dumps({"type": "event_msg", "payload": {
            "type": "thread_settings_applied", "thread_settings": {"approvals_reviewer": who}}}) + "\n"
        chat = json.dumps({"type": "response_item", "payload": {"text": "approvals_reviewer user"}}) + "\n"
        path = self.home / "r1.jsonl"
        self.assertFalse(m.auto_review(path))           # 没有记录
        self.add(1, ctx("user") + ctx("auto_review") + chat * 40)
        self.assertTrue(m.auto_review(path))
        self.assertTrue(m.auto_review(path, block=37))  # 跨块的行也能拼对
        self.start("rm -rf build")
        self.assertIsNone(self.behavior())
        self.assertEqual((self.out, self.a.queue), ({}, []))
        self.add(1, applied("user"))
        self.assertFalse(m.auto_review(path))
        self.start()
        self.spin(until=self.a.pending)
        self.spin(.1)
        self.key(93)
        self.assertEqual(self.behavior(), "deny")
        self.w.get(SID + "1").path = str(self.home / "没有这个文件")
        self.assertFalse(self.app.auto({"session_id": SID + "1"}))      # 读不到就照常弹

    def test_not_running(self):
        self.run_file.unlink()
        self.start()
        self.assertIsNone(self.behavior())

    def test_bad_token(self):
        self.run_file.write_text(json.dumps({"port": self.a.port, "token": "x", "wait": 4}), "utf-8")
        self.start()
        self.assertIsNone(self.behavior())

    def test_sys_voice(self):
        """系统语音：在哪个软件里都发 Win+H，呼吸 2 秒后回到壁纸，不影响 Codex 的听写。"""
        self.app.keys = {**self.app.keys, 18: keymap.entry("sys_voice")}
        wall = {18: m.rgb(1, 2, 3)}
        for mode in ("codex", "claude", "antigravity"):
            self.app.set_mode(mode)
            actions.press.reset_mock()
            self.key(18)
            self.key(18, False)
            self.spin(.1)
            actions.press.assert_called_once_with("win+h")
            t = self.app.breath[18]
            with mock.patch.object(self.app, "_wall", return_value=wall):
                a, b, c = (self.app.frame(t + s)[18] for s in (0, .5, 2.1))
            self.assertEqual((a, c), (wall[18], wall[18]))
            self.assertGreater(b[1], 100)
        self.assertIsNone(self.app.voice)
        actions.to_codex.assert_not_called()
        actions.press.return_value = False              # 没发出去：不呼吸，闪红
        self.key(18)
        self.spin(.1)
        self.assertNotIn(18, self.app.breath)

    def test_overview(self):
        """三家总览：按第 4 个键进出；每家上排是厂家、下排是会话；按会话跳过去，按厂家调到前台。"""
        app, desk = self.app, self.app.desk
        desk.view["claude"] = apps.View(("甲", "乙"), 0, (WORK, IDLE), False, False, WORK)
        desk.view["antigravity"] = apps.View(tuple("丙丁戊己"), 0, ("wait", IDLE, IDLE, DONE), True, True, "wait")
        self.assertEqual((app.keys[14]["action"], app.keys[18]["action"]), ("overview", "force_send"))
        self.key(14)
        self.key(14, False)
        self.spin(.1)
        self.assertTrue(app.board and desk.both)
        app.breath.clear()
        rows = {}
        for k in range(120):                            # 看 6 秒：每一排亮过的样子
            f = app.frame(100 + k / 20)
            app.phase = k / 20
            for r in range(8):
                rows.setdefault(r, []).append([f[(8 - r) * 10 + c][1:] for c in range(1, 9)])
        lit = lambda r: {sum(any(c) for c in x) for x in rows[r]}
        self.assertEqual([lit(r) for r in range(8)], [{8}, {3}, {0}, {8}, {2}, {0}, {0, 8}, {4}])       # Codex 闲着；Claude 干活；Antigravity 等批准
        self.assertEqual([c for c in range(8) if any(rows[7][0][c])], [0, 1, 2, 3])  # 最下面一排也全是会话
        self.assertEqual(len({x.index(max(x, key=sum)) for x in rows[3]}), 8)       # 白光走过每一格
        self.assertFalse(any(len(set(c)) == 1 for x in rows[0] for c in x))         # 闲着时没有白光，一直是自己的颜色
        for num, want in ((41, ("claude", "jump", 0, 41)), (51, ("claude", "front", None, 51)), (43, None), (61, None), (35, None), (16, None),
                          (81, ("codex", "front", None, 81)), (28, ("antigravity", "front", None, 28)), (11, ("antigravity", "jump", 0, 11)),
                          (13, ("antigravity", "jump", 2, 13)), (14, ("antigravity", "jump", 3, 14)), (15, None), (18, None)):
            self.key(num)
            self.key(num, False)
            self.spin(.05)
            self.assertEqual(None if desk.jobs.empty() else desk.jobs.get()[:4], want, num)
        self.key(72)
        self.spin(.05)
        self.assertEqual(self.opened, [app.watcher.slots[1].id])
        desk.view["claude"] = apps.View(("甲",), None, (IDLE,), False, False, DONE)      # 做完的会话不在列表里：上排变绿
        self.assertTrue(all(g > r and g > b for _, r, g, b in (app.frame(9)[51 + i] for i in range(8))))
        actions.press.assert_not_called()               # 总览里最右边那格也不是「强制发送」
        self.assertTrue(app.board)                      # 短按第 4 格是跳到会话，按住 1 秒才回到壁纸
        self.key(14)
        self.spin(.5)
        self.assertTrue(app.board)
        self.spin(until=lambda: not app.board)
        self.key(14, False)
        self.spin(.05)
        self.assertFalse(app.board or desk.both or app.leave)
        self.assertTrue(desk.jobs.empty())
        for num, name in ((11, "codex"), (12, "claude"), (13, "antigravity")):      # 回到壁纸后还是切换软件
            self.key(num)
            self.key(num, False)
            self.spin(.05)
            self.assertEqual(desk.jobs.get()[:4], (name, "front", None, num))
        app.breath.clear()
        self.assertEqual(app.frame(5)[45], app._wall(5, None).get(45, m.OFF))

    def test_overview_from_pc(self):
        """总览在电脑上开关：网页存下设置，灯板跟着换；托盘和灯板上的键也改同一个设置，重启后还记得。"""
        import settings
        app, wp = self.app, m.wp
        app.store = self.home / "look.json"
        app.save()
        for on in (True, False, True):
            with mock.patch.object(settings, "LOOKFILE", app.store):
                self.assertEqual(settings.set_look({"board": on})["board"], on)
            app.storestamp = None                       # 不等文件时间变
            app._reload()
            self.assertEqual((app.board, app.desk.both, app.snapshot()["board"]), (on, on, on))
        app.command("board")
        self.assertEqual((app.board, wp.load_look(app.store)["board"]), (False, False))
        self.key(14)
        self.spin(.05)
        self.assertEqual((app.board, app.desk.both, wp.load_look(app.store)["board"]), (True, True, True))
        app.look["brightness"] = 50
        app.save()
        self.assertTrue(wp.load_look(app.store)["board"])

    def test_overview_wait(self):
        """总览里 Codex 等批准：厂家那排跟着闪；危险命令闪红。按住批准时换成绿色填满。"""
        self.key(14)
        self.start("rm -rf build")
        self.spin(until=self.a.pending)
        self.spin(.1)
        f = self.app.frame(100.1)                       # 闪烁里亮着的那半
        self.assertTrue(f[81][1] > 60 and f[81][2] < 10, f[81])
        self.assertFalse(any(self.app.frame(100.6)[81][1:]))
        self.app.hold = (self.app.current(), 100)
        self.assertNotEqual(self.app.frame(100.7)[61], m.OFF)
        self.app.hold = None
        self.key(93)
        self.assertEqual(self.behavior(), "deny")

    def test_force_send(self):
        """强制发送：在别的软件里直接回车；眼前的 AI 软件在等批准时不发，免得变成批准。"""
        self.assertEqual(self.app.keys[18]["action"], "force_send")
        self.app.set_mode("antigravity")                # 上一次控制的是它，但人在别的软件里
        self.key(18)
        self.key(18, False)
        self.spin(.1)
        actions.press.assert_called_once_with("enter")
        self.assertIn(18, self.app.breath)
        self.assertEqual(self.app.desk.jobs.qsize(), 0)
        actions.press.reset_mock()
        self.app.desk.view["antigravity"] = self.app.desk.view["antigravity"]._replace(pending=True)
        with mock.patch.object(actions, "front_exe", lambda: apps.EXE["antigravity"]):
            self.key(18)
            self.spin(.1)
        actions.press.assert_not_called()
        self.start()                                    # Codex 有请求
        self.spin(until=self.a.pending)
        with mock.patch.object(actions, "front_exe", lambda: apps.EXE["codex"]):
            self.key(18)
            self.spin(.1)
        actions.press.assert_not_called()
        self.key(18)                                    # 人在别的软件里：照发
        self.spin(.1)
        actions.press.assert_called_once_with("enter")
        self.key(93)
        self.assertEqual(self.behavior(), "deny")

    def test_shortcut_while_asking(self):
        """眼前的 Claude、Antigravity 在等批准时，回车和 Esc 结尾的通用快捷键也不发。"""
        self.app.keys[21] = keymap.entry("shortcut_any", "enter")
        self.app.keys[22] = keymap.entry("shortcut_any", "ctrl+b")
        for name in ("claude", "antigravity"):
            self.app.desk.view[name] = apps.View(("a",), 0, ("wait",), True, True, "wait")
            with mock.patch.object(actions, "front_exe", lambda: apps.EXE[name]):
                self.key(21)
                self.spin(.1)
                actions.press.assert_not_called()
                self.key(22)                                # 别的快捷键照发
                self.spin(.1)
                actions.press.assert_called_once_with("ctrl+b")
                actions.press.reset_mock()
            self.key(21)                                    # 人在别的软件里：照发
            self.spin(.1)
            actions.press.assert_called_once_with("enter")
            actions.press.reset_mock()

    def test_stuck_notice(self):
        """灯板卡住要告诉用户。"""
        said = []
        self.app.overlay.toast = lambda text, *a: said.append(text)
        self.app.overlay.pin, self.app.overlay.unpin = said.append, lambda: said.append("收起")
        self.app._device()
        self.pad.online, self.pad.stuck = False, True
        self.app._device()
        self.assertFalse([t for t in said if "拔下" in t])      # 一次可能是误判
        self.app._device()
        self.assertTrue([t for t in said if "拔下" in t])
        self.assertEqual((self.app.snapshot()["on"], self.app.snapshot()["stuck"]), (False, True))
        self.pad.online, self.pad.stuck = True, False
        self.app._device()
        self.assertEqual((said[-2:], self.app.jam), (["收起", "Launchpad 已连接"], 0))

    def test_pinned_tip(self):
        """卡住的提示一直留着：别的小提示和审批窗过后会回来，收起或点掉才没有。"""
        o = self.app.overlay
        seen = lambda: (bool(o.tip.winfo_viewable()), o.tip_label.cget("text"))

        def wait(ok):
            self.spin(until=ok)
            self.assertTrue(ok(), seen())
        wait(lambda: self.app.was_online)       # 刚连上时会收起卡住的提示
        o.pin("卡住了")
        wait(lambda: seen() == (True, "卡住了"))
        o.toast("壁纸", 50)
        self.assertEqual(o.tip_label.cget("text"), "壁纸")
        wait(lambda: seen() == (True, "卡住了"))
        self.start()
        wait(lambda: o.req and not seen()[0])
        self.key(93)
        self.assertEqual(self.behavior(), "deny")
        wait(lambda: seen() == (True, "卡住了"))
        o.unpin()
        wait(lambda: not seen()[0])
        o.pin("卡住了")
        o.unpin(True)                           # 用户点掉
        wait(lambda: not seen()[0])

    def test_jump(self):
        self.key(83)
        self.spin(0.1)
        self.assertEqual(self.opened, [SID + "2"])

    def test_wallpaper(self):
        self.app.store = self.home / "look.json"
        ids = m.wp.ROUND                                # 状态壁纸默认不轮到
        acts = {w for s in m.wp.SETS.values() for k, w in s.items() if k != "idle"}
        self.assertEqual((len(ids), {i for i in m.wp.BY_ID if m.wp.BY_ID[i][2] != "状态"} - set(ids)), (40, acts))
        self.key(96)
        self.spin(0.1)
        saved = json.loads(self.app.store.read_text())
        self.assertEqual((self.app.look["wallpaper"], saved["wallpaper"]), (ids[-1], ids[-1]))
        self.key(97)
        self.spin(0.1)
        self.assertEqual(self.app.look["wallpaper"], ids[0])
        self.assertEqual(self.pad.frame[96], m.OFF)
        m.wp.save_look(self.app.store, {"wallpaper": "gem", "enabled": ["gem", "sea"], "brightness": 33})
        self.spin(0.7)                                  # 网页改了，自动换上
        self.assertEqual(self.app.look["brightness"], 33)
        for want in ("sea", "gem"):
            self.key(97)
            self.spin(0.1)
            self.assertEqual(self.app.look["wallpaper"], want)
        self.assertEqual(sorted(self.pad.frame), sorted(r * 10 + c for r in range(1, 10) for c in range(1, 10)))

    def test_walls_per_app(self):
        """每个软件用自己的壁纸：切换软件就换；换壁纸键只改当前软件的；改回统一后，单独的设置还在。"""
        app, wp = self.app, m.wp
        app.store = self.home / "look.json"
        wp.save_look(app.store, {"wallpaper": "gem", "enabled": ["gem", "sea", "fire"], "split": True, "apps": {"claude": "sea"}})
        app._reload()

        def shown(mode):
            app.set_mode(mode)
            with mock.patch.object(wp, "render", return_value={}) as r:
                app._wall(0, None)
            return r.call_args.args[0]
        self.assertEqual([shown(a) for a in wp.AGENTS], ["gem", "sea", "gem"])      # 没单独选过的用统一的
        app.set_mode("claude")
        app.switch_wall(1)
        self.assertEqual([shown(a) for a in wp.AGENTS], ["gem", "fire", "gem"])
        saved = wp.load_look(app.store)
        self.assertEqual((saved["wallpaper"], saved["apps"]), ("gem", {"claude": "fire"}))
        wp.save_look(app.store, {**saved, "split": False})
        app._reload()
        self.assertEqual([shown(a) for a in wp.AGENTS], ["gem"] * 3)
        app.switch_wall(1)
        self.assertEqual([shown(a) for a in wp.AGENTS], ["sea"] * 3)
        self.assertEqual(wp.load_look(app.store)["apps"], {"claude": "fire"})
        wp.save_look(app.store, {"split": 1, "apps": {"claude": "没有", "codex": [], "x": "gem", "antigravity": "sea"}})
        self.assertEqual({k: wp.load_look(app.store)[k] for k in ("split", "apps")}, {"split": False, "apps": {"antigravity": "sea"}})

    def test_walls_per_state(self):
        """每个软件的每个状态可以用自己的壁纸。"""
        app, wp = self.app, m.wp
        app.store = self.home / "look.json"
        base = {"wallpaper": "gem", "enabled": ["gem", "sea"], "split": True, "apps": {"claude": "sea"},
                "states": {"codex": {"work": "ring", "done": "check"}, "claude": {"work": "claude3"}}}

        def use(**new):
            wp.save_look(app.store, {**base, **new})
            app.storestamp = None
            app._reload()
            app.peek = []

        def shown(now=None, req=None):
            """正在显示的壁纸；整块变色时返回那个颜色。"""
            with mock.patch.object(wp, "render", return_value={}) as r:
                f = app._wall(time.monotonic() if now is None else now, req)
            return r.call_args.args[0] if r.called else next(iter(f.values()))
        use()
        self.assertEqual(shown(), "gem")
        self.add(0, event("task_started"))
        self.assertEqual(shown(), "ring")
        self.add(1, event("task_started") + event("task_complete"))
        self.assertEqual((app.doing(time.monotonic()), shown()), ([WORK, DONE], "ring"))     # 还有在干活的，先显示干活中
        app.switch_wall(1)                              # 换的是眼前这一格，平时的不变；这时状态壁纸也能轮到
        look = wp.load_look(app.store)
        self.assertEqual((look["states"]["codex"], look["wallpaper"]), ({"work": "glass", "done": "check"}, "gem"))
        self.add(0, event("task_complete"))
        self.assertEqual(shown(), "check")
        app.front = "codex"                             # 正看着：至少显示 8 秒，然后变回平时
        now = time.monotonic()
        self.assertEqual([shown(now + s) for s in (0, apps.SEEN - 1, apps.SEEN + 1)], ["check", "check", "gem"])
        self.assertEqual(self.w.slots[0].light, DONE)   # 会话灯不受影响，还是绿的
        app.front = None                                # 没在看：一直显示
        self.assertEqual(shown(now + 999), "check")
        app._noted(now + 999)
        self.assertEqual(shown(now + 999), "check")
        app.front = "codex"                             # 去看过一次，之后再离开也不冒出来；会话灯还是绿的
        app._noted(now + 1)
        self.assertEqual(shown(now + 1), "check")       # 刚做完就在看：先亮够 8 秒
        app._noted(now + apps.SEEN + 1)
        app.front = None
        self.assertEqual((shown(now + 999), self.w.slots[0].light), ("gem", DONE))
        self.add(1, event("task_started") + event("task_complete"))             # 又做完一次，重新出现
        self.assertEqual(shown(), "check")
        self.add(0, event("task_started") + event("error"))
        self.assertEqual((app.doing(now)[0], shown()), (ERROR, "check"))        # 出错没选壁纸，看下一个状态

        # 等批准：没选就是橙色，选了就用选的，危险命令总是红的
        safe, risky = mock.Mock(danger=""), mock.Mock(danger="会删东西")
        self.assertEqual(shown(req=safe), "flash")
        red = shown(req=risky)
        self.assertTrue(red[1] > 0 and red[2] == red[3] == 0, red)
        use(states={**base["states"], "codex": {"wait": "ask"}})
        self.assertEqual(shown(req=safe), "ask")
        self.assertEqual(shown(req=risky)[2:], (0, 0))
        app.set_mode("claude")
        self.assertEqual(shown(req=safe), "ask")        # 在 Claude 里时，Codex 来了请求也提醒
        self.assertEqual(shown(), "sea")
        app.desk.view["claude"] = apps.View(("a",), 0, (WORK,), state=WORK)
        self.assertEqual(shown(), "claude3")
        app.desk.view["claude"] = apps.View(("a",), 0, ("wait",), True, True, "wait")
        self.assertEqual(shown(), "flash")              # Claude 没选，还是橙色闪
        use(split=False)
        app.desk.view["claude"] = apps.View(("a",), 0, (WORK,), state=WORK)
        self.assertEqual(shown(), "gem")                # 统一壁纸时不分状态

        # 网页里新选的，先在灯板上显示几秒
        use()
        app.desk.view["claude"] = apps.View()
        wp.save_look(app.store, {**base, "states": {"claude": {"work": "snake", "done": "boom"}, "codex": base["states"]["codex"]}})
        app.storestamp = None                           # 两次保存太近时，文件时间可能一样
        now = time.monotonic()
        app._reload()
        self.assertEqual([shown(now + s) for s in (.5, m.PEEK + .5, m.PEEK * 2 + .5)], ["snake", "boom", "sea"])

        # 乱写的设置不会带进来
        wp.save_look(app.store, {"split": True, "states": {"claude": {"error": "cross", "work": "没有", "done": ["x"], "wait": "ask"}, "x": {}, "codex": 3}})
        self.assertEqual(wp.load_look(app.store)["states"], {"codex": {}, "claude": {"wait": "ask"}, "antigravity": {}})
        used = [w for s in wp.SETS.values() for w in s.values()]
        self.assertEqual(len(used), len(set(used)))     # 每家一套，互不重复，都放在自己的分类里
        for a, s in wp.SETS.items():
            self.assertEqual({"idle": s["idle"], **wp.clean_states(a, s)}, s)
            self.assertEqual((set(s), {wp.BY_ID[w][2] for w in s.values()}), ({"idle", *wp.STATES[a]}, {apps.NAMES[a]}))

    def test_smooth(self):
        """动画自然：画灯的节拍均匀；形状跳动时直接换，不留残影；没有一晃而过的格子。"""
        app = self.app
        speed, step = 1.5, m.FRAME
        for w in m.wp.WALLS:
            if w[2] not in (*m.wp.BRANDS, "状态") or w[0] == "flash":
                continue
            f = [m.wp.render(w[0], k * step * speed, .6) for k in range(int(w[4] / speed / step))]
            for n in f[0]:                              # 放 1.5 倍时，每次亮和每次灭都不短于 0.09 秒
                on = [any(x[n][1:]) for x in f]
                at = [k for k in range(1, len(f)) if on[k] != on[k - 1]]
                self.assertGreater(min([b - a for a, b in zip(at, at[1:])], default=9) * step, .09, (w[0], n))
        app.store = self.home / "look.json"
        with mock.patch.object(app, "current", return_value=None):
            for wall in ("codex1", "cross"):            # 换壁纸时下一帧就是新画面
                app.look["wallpaper"] = wall
                app.phase_at = None
                got = app._wall(5, None)
                self.assertEqual(got, m.wp.render(wall, app.phase, app.cfg["wallpaper_brightness"]))
        at, clock = [], [time.monotonic()]              # 用假时钟：主循环每次晚 1~5 毫秒，画灯仍然每秒 40 次
        with mock.patch.object(self.pad, "show", lambda f: at.append(clock[0])), \
                mock.patch.multiple(m.time, monotonic=lambda: clock[0], perf_counter=lambda: clock[0]):
            for k in range(1000):
                clock[0] += .001 + k % 5 / 1000
                app.tick()
        gaps = [b - a for a, b in zip(at[1:], at[2:])]
        exact, off = m.Clock(), []
        for _ in range(300):                            # 精确时钟：不倒退，和系统时钟始终相差不到 0.05 秒
            off.append((exact(), time.monotonic()))
        self.assertTrue(all(b[0] >= a[0] for a, b in zip(off, off[1:])) and all(abs(a - b) < .05 for a, b in off))
        self.assertTrue(max(gaps) < m.FRAME + .006 and abs(sum(gaps) / len(gaps) - m.FRAME) < .001, (min(gaps), max(gaps), len(at)))

    def test_paint(self):
        """主循环卡住时灯照样在动；偶尔一帧出错不要紧，也不写日志。"""
        at, count, real, quit = [], iter(range(9999)), self.app.frame, threading.Event()

        def frame(now):
            if next(count) in (4, 5, 9):
                raise IndexError
            return real(now)
        with mock.patch.object(self.pad, "show", at.append), mock.patch.object(self.app, "frame", frame), self.assertNoLogs():
            t = threading.Thread(target=self.app.paint, args=(quit,), daemon=True)
            t.start()
            time.sleep(1)                   # 主循环在等硬盘
            quit.set()
            t.join(2)
        self.assertFalse(t.is_alive())
        self.assertTrue(15 < len(at) <= 41, len(at))
        s = Session("x")
        s.state, s.loading = WORK, True     # 刚打开的会话还在翻旧记录
        self.assertEqual(s.light, IDLE)

    def test_all_walls(self):
        for wall, _, family, fn, period in m.wp.WALLS:
            for k in range(40):
                for light in m.wp.render(wall, k * period / 40, 1).values():
                    self.assertTrue(all(0 <= v <= 127 for v in light[1:]), wall)
            end = 1 if wall in ("codex2", "claude3", "anti2") or family == "状态" or wall not in m.wp.ROUND else 1 - 1e-9     # 这几款是一格一格跳的，比较跳过之后的样子
            for x in range(8):                          # 首尾无缝
                for a, b in zip(fn(x, 3, 0), fn(x, 3, end)):
                    self.assertLess(abs(a - b), 3, wall)
        brand = [w[0] for w in m.wp.WALLS if w[2] in m.wp.BRANDS]
        self.assertEqual((len(brand), len(m.wp.WALLS)), (25, 63))
        self.assertEqual({len([n for n, v in m.wp.render("flash", k / 10, 1).items() if v[1] > 20]) for k in range(80)}, {56})
        for k in range(200):                        # 终端的光标两格一起亮、一起灭
            f = m.wp.render("codex4", k * 8 / 200, 1)
            self.assertEqual(f[36], f[37])
        for wall in brand + [w[0] for w in m.wp.WALLS if w[2] == "状态" and w[0] != "flash"]:                          # 亮的格子都要够亮，其余全黑；标志停在原地
            still = wall in ("codex1", "claude1", "anti1", "codex_run", "codex_ok", "codex_ask", "codex_fail")
            f = [{n: max(v[1:]) for n, v in m.wp.render(wall, k * m.wp.BY_ID[wall][4] / 200, 1).items() if any(v[1:])} for k in range(200)]
            self.assertGreater(min(min(v.values()) for v in f if v), 55, wall)
            self.assertLess(max(map(len, f)), 45, wall)
            self.assertTrue(not still or len({frozenset(v) for v in f}) == 1, wall)
            corners = {11, 12, 17, 18, 21, 28, 61, 68, 71, 72, 77, 78}       # 球外面的四个角
            self.assertTrue(wall != "codex1" or all(len(v) == 44 and not corners & set(v) for v in f))
        for s in range(0, 360):                     # 小人左右不动，两脚着地或整个跳起
            f = {n for n, v in m.wp.render("claude2", s / 10, 1).items() if any(v[1:])}
            self.assertEqual(len(f), 28)
            self.assertIn({n % 10 for n in f if n // 10 == min(n // 10 for n in f)}, ({2, 3, 6, 7},))
        old = self.home / "old.json"
        old.write_text('{"wallpaper": 2, "brightness": 50}')
        self.assertEqual(m.wp.load_look(old)["wallpaper"], "star")

    def test_settings_web(self):
        import urllib.error
        import urllib.request
        import settings
        with mock.patch.multiple(settings, KEYFILE=self.home / "k.json", LOOKFILE=self.home / "l.json", DATA=self.home):
            srv = settings.Server()
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"

            def call(path, body=None, token=srv.token, **head):
                req = urllib.request.Request(base + path, headers={"X-Token": token, **head},
                                             data=None if body is None else json.dumps(body).encode())
                try:
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                        return r.status, r.read()
                except urllib.error.HTTPError as e:
                    return e.code, e.read()
            self.assertEqual(call("/?t=" + srv.token)[0], 200)
            self.assertEqual(call("/")[0], 403)
            self.assertEqual(call("/api/state", token="x")[0], 403)
            self.assertEqual(call("/api/state", Host="evil.example")[0], 403)
            keys = json.loads(call("/api/state")[1])["keys"]
            keys["11"] = {"action": "shortcut", "value": "Ctrl+G", "label": "", "color": "#112233"}
            self.assertEqual(call("/api/keys", keys)[0], 200)
            self.assertEqual(keymap.load(settings.KEYFILE)[11]["value"], "ctrl+g")
            keys["11"]["value"] = "ctrl+hello"
            self.assertEqual(call("/api/keys", keys)[0], 400)
            self.assertEqual(keymap.load(settings.KEYFILE)[11]["value"], "ctrl+g")
            self.assertEqual(call("/api/look", {"wallpaper": "sea"})[0], 200)
            self.assertEqual(call("/api/look", {"enabled": []})[0], 400)
            self.assertEqual(call("/api/look", {"split": True, "wallpaper": "fire", "app": "claude"})[0], 200)
            self.assertEqual(call("/api/look", {"wallpaper": "fire", "app": "word"})[0], 400)
            self.assertEqual(m.wp.load_look(settings.LOOKFILE)["apps"], {"claude": "fire"})
            self.assertEqual(m.wp.load_look(settings.LOOKFILE)["wallpaper"], "sea")
            for body, code in (({"app": "claude", "states": {"work": "snake"}}, 200), ({"app": "claude", "states": {"error": "cross"}}, 400),
                               ({"app": "word", "states": {}}, 400), ({"states": {}}, 400), ({"app": "claude", "states": []}, 400),
                               ({"app": "codex", "states": {"error": "没有"}}, 400), ({"app": "codex", "states": {"error": "cross"}}, 200)):
                self.assertEqual(call("/api/look", body)[0], code, body)
            self.assertEqual(m.wp.load_look(settings.LOOKFILE)["states"], {"codex": {"error": "cross"}, "claude": {"work": "snake"}, "antigravity": {}})

            # 真机照片和实时灯光
            self.assertEqual(call("/api/photo", token="x")[0], 403)
            self.assertEqual(call("/api/photo")[1][8:12], b"WEBP")
            self.assertEqual(call("/api/lights", token="x")[0], 403)
            self.pad.shown = {11: m.rgb(1, 2, 3), 99: m.rgb(127, 0, 9)}
            self.a.lights = self.app.snapshot
            (self.home / "runtime.json").write_text(json.dumps({"port": self.a.port, "token": self.a.token}))
            req = urllib.request.Request(base + "/api/lights", headers={"X-Token": srv.token})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                d = json.loads(r.readline())
                self.assertEqual((d["on"], len(d["hex"])), (True, 81 * 6))
                self.assertEqual(d["hex"][8 * 6:9 * 6], "7f0009")       # 右上角标志灯
                self.assertEqual(d["hex"][72 * 6:73 * 6], "010203")     # 左下角
                self.assertEqual(self.a.viewers, 1)
                self.pad.shown = {11: m.rgb(9, 9, 9)}
                start = time.monotonic()
                self.assertEqual(json.loads(r.readline())["hex"][72 * 6:73 * 6], "090909")
                self.assertLess(time.monotonic() - start, .5)
            for _ in range(120):
                if not self.a.viewers:
                    break
                time.sleep(.05)
            self.assertEqual(self.a.viewers, 0)         # 网页关掉后不再占用
            srv.shutdown()
            srv.server_close()

    def test_bright_and_send(self):
        self.app.store = self.home / "look.json"
        got = []
        self.pad.brightness = got.append
        for _ in range(4):
            self.key(98)
        self.spin(0.1)
        self.assertEqual(got, [127, 20, 50, 80])
        self.assertEqual(json.loads(self.app.store.read_text())["brightness"], 80)
        actions.press.assert_not_called()           # 亮度键不会误发送
        self.key(39)
        self.spin(0.1)
        actions.press.assert_called_once_with("enter")

    def test_voice(self):
        num = next(n for n, k in self.app.keys.items() if k["action"] == "voice")
        key = self.app.cfg["voice_key"]

        def sent():
            return [c.args for c in actions.to_codex.call_args_list].count((key,))
        self.app.key(num, True, 10)             # 短按：开始并保持
        self.app.key(num, False, 10.1)
        self.assertEqual((sent(), self.app.voice), (1, "on"))
        self.app.key(num, True, 15)             # 再按：结束，松开不再发
        self.app.key(num, False, 15.1)
        self.assertEqual((sent(), self.app.voice), (2, None))
        self.app.key(num, True, 20)             # 按住说话，松开结束
        self.app.key(num, False, 23)
        self.assertEqual((sent(), self.app.voice), (4, None))

    def test_voice_anywhere(self):
        """语音键给眼前的软件：AI 软件用自带听写，别的软件用 Win+H，不再跳回上一次控制的软件。"""
        num = next(n for n, k in self.app.keys.items() if k["action"] == "voice")
        jobs = lambda: [self.app.desk.jobs.get()[:3] for _ in range(self.app.desk.jobs.qsize())]
        sent = lambda: (actions.press.call_count, actions.to_codex.call_count)

        def tap(t, app):
            actions.front_app.return_value = app
            self.app.key(num, True, t)
            self.app.key(num, False, t + .1)
            return self.app.voice, self.app.voice_to
        self.spin(.1)
        self.app.set_mode("claude")
        self.assertEqual(tap(10, "weixin.exe"), ("on", "windows"))
        self.assertEqual(tap(20, "weixin.exe"), (None, "windows"))
        self.assertEqual((sent(), jobs()), ((2, 0), []))
        actions.press.assert_called_with("win+h")
        self.app.key(num, True, 30)             # 按住说话，松开结束
        self.app.key(num, False, 33)
        self.assertEqual((sent(), self.app.voice), ((4, 0), None))
        self.assertEqual(tap(40, "claude.exe"), ("on", "claude"))
        self.assertEqual((sent(), jobs()), ((4, 0), [("claude", "voice", None)]))
        self.assertEqual(tap(50, "chrome.exe"), ("on", "windows"))      # 那边早停了：在这里重新开始
        self.assertEqual(tap(60, "chatgpt.exe"), ("on", "codex"))
        self.assertEqual(sent(), (5, 1))
        actions.mic_on.side_effect = lambda who: who == "codex"
        self.assertEqual(tap(70, "chrome.exe"), (None, "codex"))        # 那边还在说：结束那边
        self.assertEqual(sent(), (5, 2))
        actions.mic_on.side_effect = None
        actions.mic_on.return_value = False
        self.assertEqual(tap(time.monotonic(), "")[1], "claude")        # 停在桌面：给上一次控制的软件
        self.spin(.6)
        self.assertEqual(self.app.voice, "on")                          # 刚开始，麦克风可能还没打开
        self.app.voice_at -= 5
        self.spin(.6)
        self.assertIsNone(self.app.voice)                               # 自己停了，灯跟着灭
        actions.press.return_value, actions.blocked.return_value = False, True
        with mock.patch.object(self.app.overlay, "toast") as toast:
            self.assertEqual(tap(90, "cockpit.exe")[0], None)
        self.assertIn("管理员", toast.call_args.args[0])

    def test_service_restarted(self):
        """MIDI 服务换过、又连不上：控制台重启自己一次。只是拔了线就不重启。"""
        self.app.restart = mock.Mock()
        self.app._device()
        self.pad.online = False
        for _ in range(6):
            self.app._device()
        self.app.restart.assert_not_called()
        actions.midi_pid.return_value = 2
        for _ in range(6):
            self.app._device()
        self.app.restart.assert_called_once()

    def test_stuck_reset(self):
        """灯板卡住：有管理员权限就自己结束死锁的服务，没有就请用户运行修复工具。"""
        for admin in (True, False):
            self.app.jam, self.pad.stuck = 1, True
            with mock.patch.multiple(actions, is_admin=lambda: admin, reset_midi=mock.DEFAULT) as a, \
                    mock.patch.object(self.app.overlay, "pin") as toast:
                self.app._device()
                time.sleep(.1)
            self.assertEqual(a["reset_midi"].call_count, int(admin))
            self.assertEqual("修复灯板" in toast.call_args_list[0].args[0], not admin)

    def test_spinning(self):
        """Win+H 发出去了却一直没打开麦克风：提醒一次。打开过、或又按一次关掉的，不提醒。"""
        self.app.keys = {**self.app.keys, 18: keymap.entry("sys_voice")}
        self.spin(.1)

        def run(during=lambda: None):
            with mock.patch.object(m, "SPIN", .3), mock.patch.object(self.app.overlay, "toast") as toast:
                self.key(18)
                self.key(18, False)
                self.spin(.1)
                during()
                self.spin(1)
                return m.SPINNING in [c.args[0] for c in toast.call_args_list]
        self.assertTrue(run())
        self.assertFalse(run(lambda: self.key(18)))
        self.assertFalse(run(lambda: setattr(actions.mic, "return_value", (2, False))))

    def test_open_as_user(self):
        """控制台是管理员时，打开的网址和软件仍然是普通权限。"""
        with mock.patch.object(actions, "is_admin", return_value=True), mock.patch.object(actions.subprocess, "Popen") as p, \
                mock.patch.object(actions.os, "startfile") as s:
            self.assertTrue(actions.open_target("https://example.com"))
            p.assert_called_once_with('explorer.exe "https://example.com"')
            s.assert_not_called()

    def test_blocked(self):
        """管理员软件在前台时不假装发出去了。"""
        with mock.patch.object(actions, "_level", side_effect=lambda pid: 0x2000 if pid == os.getpid() else 0x3000):
            self.assertTrue(REAL_BLOCKED(actions.u32.GetDesktopWindow()))
        self.assertIn(actions._level(os.getpid()), (0x2000, 0x2100, 0x3000))
        for who in actions.MIC_NAME:
            self.assertIn(REAL_MIC(who)[1], (True, False, None))

    def test_other_app(self):
        """切到 Antigravity 后，按键给它，不给 Codex。"""
        jobs = lambda: [self.app.desk.jobs.get()[:3] for _ in range(self.app.desk.jobs.qsize())]
        self.key(13)
        self.spin(0.1)
        self.assertEqual(jobs(), [("antigravity", "front", None)])
        self.assertIn(13, self.app.breath)      # 按下后呼吸 2 秒，然后回到壁纸
        t = self.app.breath[13]
        wall = {11: m.rgb(1, 2, 3), 13: m.rgb(1, 2, 3)}
        with mock.patch.object(self.app, "_wall", return_value=wall):
            seen = [self.app.frame(t + s)[13] for s in (0, .5, 1.5, 2.1)]
            self.assertEqual(self.app.frame(t)[11], wall[11])
        self.assertEqual((seen[0], seen[3]), (wall[13], wall[13]))
        self.assertTrue(max(seen[1][1:]) > 100 and max(seen[2][1:]) > 100 and seen[1] != seen[2])
        self.app.set_mode("antigravity")
        view = apps.View(("a", "b"), 0, (IDLE, WORK), False)
        self.app.desk.view["antigravity"] = view
        for n in (82, 91, 95, 39, 19):
            self.key(n)
            self.key(n, False)
        self.key(94)                            # 没有请求：不批准
        self.spin(1.2)
        self.key(94, False)
        self.assertEqual([j[1:] for j in jobs()], [("jump", 1), ("step", -1), ("new", None), ("send", None), ("stop", None)])
        self.assertEqual(self.pad.frame[83], m.OFF)
        self.app.desk.view["antigravity"] = view._replace(waiting=True, pending=True)
        self.key(94)
        self.spin(0.6)
        self.assertEqual(jobs(), [])            # 不到 1 秒不批准
        self.spin(until=self.app.desk.jobs.qsize)
        self.assertEqual(jobs(), [("antigravity", "approve", None)])
        self.key(94, False)
        self.spin(0.1)
        actions.press.assert_not_called()
        actions.to_codex.assert_not_called()
        self.start()                            # Codex 的请求优先
        self.spin(until=self.a.pending)
        self.spin(0.1)
        self.key(93)
        self.assertEqual(self.behavior(), "deny")
        self.assertEqual(jobs(), [])

    def test_custom_keys(self):
        self.app.keyfile = self.home / "keymap.json"
        keys = keymap.defaults()
        keys[11] = keymap.entry("text", "你好", color="#ffffff")
        keys[12] = keymap.entry("shortcut", "Ctrl + Shift + G")
        keys[13] = keymap.entry("open", "https://example.com")
        keys[14] = keymap.entry("shortcut_any", "enter")
        keys[91], keys[94] = keys[94], keys[91]         # 批准键换位置
        keymap.save(keys, self.app.keyfile)
        with mock.patch.multiple(actions, type_text=mock.DEFAULT, open_target=mock.DEFAULT):
            self.spin(0.7)
            self.assertEqual(self.pad.frame[11], (3, 108, 108, 108))
            for n in (11, 12, 13):
                self.key(n)
            self.spin(0.1)
            actions.type_text.assert_called_once_with("你好")
            actions.to_codex.assert_called_once_with("ctrl+shift+g")
            actions.open_target.assert_called_once_with("https://example.com")
        self.start()
        self.spin(until=self.a.pending)
        self.spin(0.1)
        self.key(14)
        self.spin(0.1)
        actions.press.assert_not_called()               # 自定义回车在审批时也不发
        self.key(91)
        self.assertEqual(self.behavior(), "allow")
        self.app.keyfile.write_text("{坏的", "utf-8")
        self.spin(0.7)
        self.assertEqual(self.app.keys[91]["action"], "approve")    # 配置坏了继续用原来的

    def test_keymap_check(self):
        self.assertEqual(keymap.clean({}), keymap.defaults())
        for bad in ({"99": keymap.entry("send")}, {"11": {"action": "x"}}, {"11": keymap.entry("text")},
                    {"11": keymap.entry("shortcut", "ctrl+")}, {"11": keymap.entry("shortcut", "ctrl+foo")},
                    {"11": keymap.entry("send", color="red")}):
            with self.assertRaises(ValueError, msg=bad):
                keymap.clean(bad)
        for name in keymap.NAMED + list(keymap.MODS) + list(keymap.PUNCT):
            self.assertIn(name, actions.VK)

    def test_effort(self):
        self.spin(0.1)
        lit = [n for n in EFFORT_KEYS if self.pad.frame[n][3] > 50]
        self.assertEqual(lit, [49, 59, 69])         # 数据库里是 high
        self.add(0, json.dumps({"type": "event_msg", "payload": {"type": "thread_settings_applied",
                 "thread_settings": {"model": "m1", "reasoning_effort": "low"}}}) + "\n")
        self.spin(0.1)
        self.assertEqual([n for n in EFFORT_KEYS if self.pad.frame[n][3] > 50], [49])

        def fake(level):
            time.sleep(.2)
            if level == "ultra":
                raise m.effort.Failed("当前模型的滑块上没有这一档")
            return "GPT 极高"
        self.app.effort.set_fn = fake
        quiet = lambda: not self.app.target and not self.app.blink      # 不等固定时间，电脑忙时提示窗画得慢
        self.key(79)
        self.spin(until=lambda: self.app.active().effort == "xhigh" and quiet())
        self.assertEqual([n for n in EFFORT_KEYS if self.pad.frame[n][3] > 50], [49, 59, 69, 79])
        self.key(89)
        self.spin(until=lambda: self.app.missing and quiet())
        self.spin(until=lambda: self.pad.frame[89] == m.OFF)
        self.assertEqual(self.pad.frame[89], m.OFF)
        self.assertIsNone(self.app.target)

    def test_effort_names(self):
        for text, want in (("GPT-6.3 Astra \xa0 极高", "xhigh"), ("GPT-6.3 Astra \xa0 Ultra", "ultra"),
                           ("GPT-6.3 Astra   中", "medium"), ("别的按钮", None)):
            self.assertEqual(m.effort.name_to_effort(text), want)


class TestLink(unittest.TestCase):
    """灯板通信在单独的线程里，卡死时不拖累主程序。"""

    class Slow:
        online, error, closed, why, opened = False, "没找到设备", -99, "", 0

        def __init__(self):
            self.events, self.shown, self.log, self.gate = queue.SimpleQueue(), {}, [], threading.Event()
            self.gate.set()

        def check(self): return self.why

        def open(self):
            self.gate.wait()
            self.online, self.why, self.opened = True, "", time.monotonic()
            return True

        def show(self, f):
            if not self.gate.is_set():              # 发送失败，关端口时卡住
                self.online = False
                self.gate.wait()
            self.shown = dict(f)

        def brightness(self, v): self.log.append(v)

        def close(self, restore=True): self.online, self.closed = False, time.monotonic()

    def until(self, ok, secs=4):
        end = time.monotonic() + secs
        while not ok() and time.monotonic() < end:
            time.sleep(.01)
        self.assertTrue(ok())

    def test_stuck(self):
        slow = self.Slow()
        with mock.patch.object(pad.Link, "STUCK", .3):
            link = pad.Link(slow)
            link.brightness(80)
            link.show({11: 1})
            self.until(lambda: slow.shown == {11: 1} and slow.log == [80])
            self.assertTrue(link.online and not link.stuck)
            slow.gate.clear()
            start = time.monotonic()
            for i in range(50):
                link.show({11: i})
                link.brightness(90)
            self.assertLess(time.monotonic() - start, .2)       # 主程序不用等
            self.until(lambda: link.stuck)
            self.assertFalse(link.online)
            self.assertIn("没有答复", link.error)
            slow.gate.set()                                     # 拔插后自动恢复，亮度也重新设
            self.until(lambda: link.online and slow.shown == {11: 49} and slow.log[-1] == 90)
            link.close()
            self.assertFalse(link.thread.is_alive())

    def test_rest(self):
        """关掉连接后要歇一会儿才重连，接得太快会弄死 MIDI 服务。"""
        slow = self.Slow()
        link = pad.Link(slow)
        self.until(lambda: link.online)
        slow.why = "USB 已拔下"
        self.until(lambda: not link.online)
        self.assertEqual(link.error, "USB 已拔下")
        self.until(lambda: link.online, 9)
        self.assertGreaterEqual(slow.opened - slow.closed, pad.REST)
        link.close()

    def test_check(self):
        """USB 还插着时，偶尔没列出灯板不断开；真的拔了、重新插过、一直没列出才断开。"""
        p, here, gone = pad.Pad(), (1, 1), (None, 1)
        p.seen = 5

        def look(ports, when=5):
            with mock.patch.multiple(pad, find_ports=lambda: ports, arrival=lambda: when):
                return p.check()
        self.assertEqual([look(here), look(gone), look(gone), look(here), p.miss], ["", "", "", "", 0])
        self.assertEqual([bool(look(gone)) for _ in range(pad.MISSES)], [False] * (pad.MISSES - 1) + [True])
        p.miss = 0
        self.assertEqual((look(here, 0), look(here, 6)), ("USB 已拔下", "USB 重新插过"))
        self.assertEqual(look(here, None), "")          # 查不到 USB 信息时只看端口列表


class TestApps(unittest.TestCase):
    def test_current(self):
        names = ["树莓派", "树莓派美国IP", "一个特别特别长的会话名字"]
        f = apps.current_index
        self.assertEqual(f("antigravity", names, "树莓派美国IP - CN2USA_Ras..."), 1)
        self.assertEqual(f("antigravity", names, "一个特别特别长的会... - x"), 2)
        self.assertIsNone(f("antigravity", names, "别的 - x"))
        self.assertEqual(f("claude", names, "树莓派 — Claude"), 0)
        self.assertIsNone(f("claude", names, "Claude"))

    def test_claude_buttons(self):
        """Claude 的批准按钮：真的在问才算，连续 2 秒才提醒。"""
        class B:
            def __init__(self, name, on=1): self.CurrentName, self.CurrentIsEnabled = name, on
        desk = apps.Desk(start=False)
        ask = lambda *b: mock.patch.object(desk, "_all", lambda h, k: list(b))
        for names in (("Allow once", "Deny"), ("允许一次", "拒绝"), ("Allow once Ctrl Enter", "Decline Esc"), ("Allow once ⌘⏎", "Deny")):
            with ask(*map(B, names)):
                self.assertIsNotNone(desk._pair(1), names)
        for b in ([B("Always allow")], [B("Allow once"), B("Deny", 0)], [B("Allow once")], [B("Allow once in chat"), B("Deny")],
                  [B("Allow once"), B("Deny"), B("Deny")], [B("Deny access"), B("Allow once")]):
            with ask(*b):
                self.assertIsNone(desk._pair(1), [x.CurrentName for x in b])
        with mock.patch.multiple(actions, _window=lambda *a: 1, title=lambda h: "a — Claude", is_front=lambda *a: True), \
                mock.patch.object(desk, "links", lambda *a: [("a", None), ("b", None)]):
            with ask(B("Allow once"), B("Deny")):
                v = desk.read("claude")
                self.assertEqual((v.waiting, v.pending, v.lights), (False, True, (WORK, IDLE)))     # 刚问的 2 秒内算干活中
                desk.asked -= apps.HOLD
                v = desk.read("claude")
                self.assertEqual((v.waiting, v.lights), (True, ("wait", IDLE)))
            with ask():
                self.assertEqual(desk.read("claude")[3:5], (False, False))
                self.assertIsNone(desk.asked)

    def test_claude_working(self):
        """Claude 有停止回答的按钮就是干活中，消失 2 秒是做完了，看过 8 秒后回到平时。"""
        class B:
            CurrentIsEnabled = 1
            def __init__(self, name): self.CurrentName = self.CurrentClassName = name
        desk, clock, front, lights = apps.Desk(start=False), [100.0], [False], [()]

        def read(*names, at="a", after=1):
            clock[0] += after
            with mock.patch.object(desk, "_all", lambda h, k: [B(n) for n in names]), \
                    mock.patch.object(desk, "links", lambda *a: [("a", None), ("b", None)]), \
                    mock.patch.object(apps.time, "monotonic", lambda: clock[0]), \
                    mock.patch.multiple(actions, _window=lambda *a: 1, title=lambda h: at + " — Claude", is_front=lambda *a: front[0]):
                v = desk.read("claude")
            self.assertEqual(v.state, v.lights["ab".index(at)])
            lights[0] = v.lights
            return v.state
        for name in ("Stop response", "Stop Claude response", "Stop Claude’s reply", "Stop Claude's response Esc", "停止回复"):
            self.assertEqual(read(name), WORK, name)
        for name in ("Stop", "停止", "Stop dictation", "Stopped working", "Stop recording", "Stop response"):
            self.assertEqual(bool(apps.BUSY.match(name)), name == "Stop response", name)
        self.assertEqual([read(), read(), read(after=60)], [WORK, DONE, DONE])      # 没在看，一直算没看过
        front[0] = True
        self.assertEqual(read(), IDLE)
        self.assertEqual([read("Stop response"), read(after=3), read(after=7), read(after=2)], [WORK, DONE, DONE, IDLE])

        # 离开时还在干活的会话，灯继续亮；几个可以同时亮
        both = lambda *names, at="a", after=1: (read(*names, at=at, after=after), lights[0])[1]
        self.assertEqual(both("Stop response"), (WORK, IDLE))
        self.assertEqual(both(at="b"), (WORK, IDLE))
        self.assertEqual([both("Stop response", at="b") for _ in range(2)], [(WORK, WORK)] * 2)
        self.assertEqual(both("Stop response", after=5), (WORK, WORK))
        self.assertEqual(both("Stop response"), (WORK, WORK))
        self.assertEqual([both(at="b", after=5), both(at="b", after=3)], [(WORK, WORK), (WORK, DONE)])          # 回来先等 2 秒再算做完
        self.assertEqual(both(at="b", after=apps.STALE), (UNKNOWN, IDLE))        # 太久没打开，不知道做完没有
        self.assertEqual([both(), both(after=3), both(after=9)], [(WORK, IDLE), (DONE, IDLE), (IDLE, IDLE)])
        both("Stop response")
        self.assertEqual([both("Stop response", at="b"), both(at="b"), both(at="b", after=3)], [(WORK, WORK), (WORK, IDLE), (WORK, IDLE)])   # 刚切过来，按钮还是上一个会话的
        self.assertEqual(both(at="b", after=apps.FORGET), (IDLE, IDLE))
        hit = []
        with mock.patch.object(desk, "_all", lambda h, k: [B("Stop"), B("Stop response")]), \
                mock.patch.object(desk, "_invoke", lambda b: hit.append(b.CurrentName)):
            desk._stop("claude", 1)
        self.assertEqual(hit, ["Stop response"])

    def test_db(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"

            def put(status, wait, killed=0):
                con = sqlite3.connect(p)
                con.execute("create table if not exists conversation_summaries(conversation_id, title, status, "
                            "has_waiting_steps, nesting_depth, last_modified_time, killed)")
                con.execute("delete from conversation_summaries")
                con.execute("insert into conversation_summaries values('1','a',?,?,0,1,?)", ("CASCADE_RUN_STATUS_" + status, wait, killed))
                con.commit()
                con.close()
                db.poll()
                return db.light("a")
            db = apps.AgDb(p)
            with mock.patch.object(apps, "HOLD", 0):
                self.assertEqual([put("IDLE", 0), put("RUNNING", 0), put("RUNNING", 1), put("IDLE", 0)],
                                 [IDLE, WORK, "wait", DONE])
                self.assertNotEqual(put("RUNNING", 1, killed=1), "wait")    # 会话已终止，不用再批
                put("RUNNING", 1)
                db.poll(alive=False)                                        # 软件关了，旧状态不算
                self.assertEqual((db.lights(), db.light("a")), ([], IDLE))
            self.assertEqual((put("RUNNING", 1), db.pending("a")), (WORK, True))    # 刚开始等：先不提醒，但批准键有效
            db.since["1"] -= apps.HOLD
            self.assertEqual(put("RUNNING", 1), "wait")
            self.assertEqual((put("RUNNING", 0), db.since), (WORK, {}))
            self.assertEqual(put("RUNNING", 1), WORK)                       # 重新计时
            put("IDLE", 0)
            self.assertEqual((db.light("a", seen=True), db.news(True), db.news(False)), (DONE, [DONE], [DONE]))     # 刚做完，看着也先亮几秒
            db.done["1"] -= apps.SEEN
            self.assertEqual((db.news(False), db.news(True), db.news(False), db.lights()), ([DONE], [IDLE], [IDLE], [DONE]))   # 看过一次就不再提醒
            put("RUNNING", 0)
            put("IDLE", 0)
            self.assertEqual(db.news(False), [DONE])                        # 又做完一次，重新提醒
            db.done["1"] -= apps.SEEN
            self.assertEqual(db.light("a", seen=True), IDLE)
            self.assertEqual(db.light("a"), IDLE)


class TestFlame(unittest.TestCase):
    def test_like_fire(self):
        """紫焰和橙色火焰一样，有真正不亮的格子。"""
        import wallpaper as wp
        for s in range(30):
            off = {i: {n for n, c in wp.render(i, s * .2, .6).items() if max(c[1:]) <= 1} for i in ("fire", "flame")}
            self.assertTrue(off["flame"], s)
            self.assertLess(len(off["fire"] ^ off["flame"]), 12, s)


class TestTray(Base):
    def test_words(self):
        self.assertEqual([tray.words(*x) for x in ((True, False, "claude"), (False, False, "codex"), (False, True, "codex"))],
                         ["已连接，正在控制 Claude", "没有连接灯板", "灯板卡住了：把 USB 线拔下，等 3 秒再插回"])

    def test_clicks(self):
        """左键打开网页，双击只算一次；右键菜单的文字和顺序；状态变了才更新图标。"""
        with mock.patch.object(tray.Tray, "start"):
            t = tray.Tray()
        t.hwnd, t.shown = 1, True
        with mock.patch.object(tray.u32, "DefWindowProcW", return_value=0), mock.patch.object(tray.Tray, "_icon") as icon, \
                mock.patch.object(tray.u32, "PostMessageW") as post:
            for l in (0x201, 0x202, 0x203, 0x202, 0x200):
                t._proc(1, tray.CALL, 0, l)
            self.assertEqual((t.events.get_nowait(), t.events.empty()), ("open", True))
            for i, item in enumerate(tray.MENU, 1):
                with mock.patch.object(tray.u32, "TrackPopupMenu", return_value=i if item else 0), \
                        mock.patch.object(tray.u32, "SetForegroundWindow"), \
                        mock.patch.object(actions, "autostart", return_value=False), \
                        mock.patch.object(actions, "flip_autostart", return_value=True):
                    t._proc(1, tray.CALL, 0, 0x205)
                want = item and item[0].replace("auto", "auto_on")
                self.assertEqual(None if t.events.empty() else t.events.get_nowait(), want)
            post.reset_mock()
            t.tell(True, "已连接")
            t.tell(True, "已连接")
            self.assertEqual(post.call_count, 1)
            t._proc(1, tray.TELL, 0, 0)
            icon.assert_called_once_with()
        with mock.patch.object(actions, "autostart", return_value=True):
            t.board = True
            h, buf, got = t.menu(), tray.C.create_unicode_buffer(99), []
        tick = [i for i in range(10) if i not in (1, 4, 8) and tray.u32.GetMenuState(tray.W.HMENU(h), i, 0x400) & 8]
        self.assertEqual(tick, [3, 7])
        for i in range(tray.u32.GetMenuItemCount(tray.W.HMENU(h))):
            tray.u32.GetMenuStringW(tray.W.HMENU(h), i, buf, 99, 0x400)
            got.append(buf.value)
        tray.u32.DestroyMenu(h)
        self.assertEqual([x for x in got if x], ["已连接", "打开设置网页", "灯板显示三家总览", "自检", "重启控制台", "开机自动启动", "退出"])

    def test_commands(self):
        """设置网页的后台程序只启动一次，退出后再点才重新启动。"""
        import types
        app = types.SimpleNamespace(overlay=mock.Mock(), restart=mock.Mock(), approvals=mock.Mock(), page=None, opening=threading.Lock())
        app.open_page = lambda: m.App.open_page(app)
        p = mock.Mock(**{"stdout.readline.return_value": "http://127.0.0.1:1/?t=x\n", "poll.return_value": None})
        with mock.patch.object(m.subprocess, "Popen", return_value=p) as run, mock.patch.object(actions, "start") as start:
            m.App.open_page(app)
            m.App.open_page(app)
            self.assertEqual((run.call_count, start.call_count), (1, 2))
            start.assert_called_with("http://127.0.0.1:1/?t=x")
            p.poll.return_value = 0
            m.App.open_page(app)
            self.assertEqual(run.call_count, 2)
            m.App.command(app, "check")
            self.assertTrue(Path(start.call_args[0][0]).exists())
            m.App.command(app, "restart")
            m.App.command(app, "quit")
        self.assertTrue(app.restart.called and app.approvals.quit.set.called)


class TestStart(unittest.TestCase):
    def test_calm(self):
        """只在变成「实时」时改，别的不动。"""
        for now, want in ((0x100, True), (0x20, None), (0x8000, None)):
            with mock.patch.object(actions.k32, "GetPriorityClass", return_value=now), \
                    mock.patch.object(actions.k32, "SetPriorityClass") as put:
                self.assertEqual((actions.calm(), put.called), (want, bool(want)))

    def test_autostart(self):
        """计划任务：管理员权限、登录时、用电池也运行、不限时间、普通优先级。认得出换了文件夹和停用的任务。"""
        import types
        import xml.etree.ElementTree as ET
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        kept, done = {}, lambda code=0, out=b"": types.SimpleNamespace(returncode=code, stdout=out)

        def task(*args):
            if args[0] == "/create":
                kept["xml"] = Path(args[2]).read_text("utf-16")
            return done(0 if kept else 1, kept.get("xml", "").encode("oem"))
        with mock.patch.object(actions, "_task", side_effect=task) as run, mock.patch.object(actions, "TASKS", Path(home.name)):
            self.assertFalse(actions.autostart())
            (Path(home.name) / actions.TASK).mkdir()    # 文件读不了时改问 schtasks
            self.assertFalse(actions.run_autostart())
            self.assertTrue(actions.set_autostart(True) and actions.autostart() and actions.run_autostart())
            run.assert_called_with("/run")
            x = {e.tag.split("}")[1]: e.text for e in ET.fromstring(kept["xml"].split("\n", 1)[1]).iter()}
            self.assertEqual([x[k] for k in ("RunLevel", "LogonType", "DisallowStartIfOnBatteries", "StopIfGoingOnBatteries",
                                             "ExecutionTimeLimit", "Priority")],
                             ["HighestAvailable", "InteractiveToken", "false", "false", "PT0S", "5"])
            self.assertTrue(x["Command"].endswith("pythonw.exe") and x["Arguments"] == f'"{ROOT / "main.py"}" --replace')
            good = kept["xml"]
            for bad in (good.replace(str(ROOT), "X:\\old"), good.replace("<Settings>", "<Settings><Enabled>false</Enabled>")):
                kept["xml"] = bad
                self.assertFalse(actions.autostart())

    def test_admin(self):
        """有管理员权限时交给资源管理器打开，网址和路径都要带引号。"""
        with mock.patch.object(actions, "is_admin", return_value=True), mock.patch.object(actions.subprocess, "Popen") as run:
            for value in ("http://127.0.0.1:1/?t=a-b_c", "D:\\有 空格\\自检.bat"):
                actions.start(value)
                run.assert_called_with(f'explorer.exe "{value}"')


class TestWorkLight(unittest.TestCase):
    def test_lights(self):
        """干活中的会话灯：颜色连续变化、各格不同步，不会像做完了、等批准、出错。"""
        at = [i / 40 for i in range(40 * 120)]
        rows = [[m.state_light(WORK, t, seat=s)[1:] for t in at] for s in range(8)]
        for row in rows:
            self.assertTrue(all(b >= 65 and b >= max(r, g) * .74 for r, g, b in row))       # 一直带蓝，不会是绿、橙、红
            self.assertLess(max(abs(p - q) for x, y in zip(row, row[1:]) for p, q in zip(x, y)), 16)       # 每帧变一点，不跳
            self.assertTrue(max(r for r, _, _ in row) > 90 and max(g for _, g, _ in row) > 90)      # 真的有粉有青
        for i in range(8):
            for j in range(i):
                gap = [max(abs(p - q) for p, q in zip(x, y)) for x, y in zip(rows[i], rows[j])]
                self.assertGreater(sum(g > 20 for g in gap) / len(gap), .6, (i, j))         # 大部分时间颜色明显不同
        self.assertLess(max(m.state_light(WORK, 1, False, 0)[1:]), max(m.state_light(WORK, 1, True, 0)[1:]))
        self.assertEqual(m.state_light("done", 1, seat=3), m.state_light("done", 1))


class TestSpeed(unittest.TestCase):
    def test_speed(self):
        import types
        import main as m
        app = types.SimpleNamespace(mode='codex', phase=0.0, phase_at=None, look={"speed": 1, "wallpaper": "haze"}, hold=None,
                                    cfg={"wallpaper_brightness": .6}, store=None, slot=lambda *a: ("codex", None), peek=[],
                                    overlay=types.SimpleNamespace(toast=lambda *a: None), save=lambda: None)
        m.App._wall(app, 100, None)
        m.App._wall(app, 101, None)
        self.assertAlmostEqual(app.phase, 1)
        app.look["speed"] = 3
        m.App._wall(app, 101, None)             # 变速瞬间画面不跳
        self.assertAlmostEqual(app.phase, 1)
        m.App._wall(app, 102, None)
        self.assertAlmostEqual(app.phase, 4)
        m.App.switch_speed(app)                 # 最快之后回到最慢
        self.assertEqual(app.look["speed"], .25)
        self.assertEqual([m.wp.clean_speed(v) for v in (None, "x", 0, 99, 2)], [1, 1, .25, 3, 2])


class TestPurple(unittest.TestCase):
    def test_no_blue(self):
        """紫色系在灯珠上不能偏蓝，任何亮度都一样；也不能偏粉。"""
        import wallpaper as wp
        for i, _, family, fn, period in wp.WALLS:
            if family != "紫":
                continue
            for s in range(60):
                for n in range(56):
                    r, g, b = fn(n % 8, n // 8, s / 60)
                    self.assertLessEqual(r, b * .78 + g * .25 + 1e-6, (i, s))
            for k in (.05, .2, .6, 1):
                for s in range(60):
                    for _, r, g, b in wp.render(i, period * s / 60, k).values():
                        self.assertGreaterEqual(r, b * wp.RED, (i, k, s))
                        self.assertLessEqual(g, max(r, b), (i, k, s))


if __name__ == "__main__":
    unittest.main()
