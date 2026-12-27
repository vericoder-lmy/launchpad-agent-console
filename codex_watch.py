# -*- coding: utf-8 -*-
"""读取 Codex 本机会话：列表来自 state_5.sqlite，状态来自会话记录文件。全程只读。"""
import json
import os
import sqlite3
import time
from pathlib import Path

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
SLOTS = 8
TAIL = 4 * 1024 * 1024      # 首次只看文件末尾这么多
STALE = 600                 # 干活中但这么久没动静 -> 状态不明

IDLE, WORK, DONE, WAIT, ERROR, UNKNOWN = "idle", "work", "done", "wait", "error", "unknown"
MARKS = {"task_started": WORK, "task_complete": DONE, "turn_aborted": IDLE, "error": ERROR}


def auto_review(path, block=1 << 20):
    """这个会话现在是不是「帮我批准」（由 Codex 自己审）。从记录文件末尾往前找最近一次设置，找不到算不是。"""
    with open(path, "rb") as f:
        pos, rest = f.seek(0, os.SEEK_END), b""
        while pos > 0:
            size = min(block, pos)
            pos -= size
            f.seek(pos)
            lines = (f.read(size) + rest).split(b"\n")
            rest = lines.pop(0) if pos else b""         # 开头可能是半行，和前一块拼起来再看
            for ln in reversed(lines):
                if b"approvals_reviewer" not in ln:
                    continue
                try:
                    d = json.loads(ln)
                    body = d.get("payload") or {}
                    if d.get("type") == "event_msg" and body.get("type") == "thread_settings_applied":
                        body = body.get("thread_settings") or {}
                    elif d.get("type") != "turn_context":
                        continue                        # 只是聊天内容里提到这个词
                    if body.get("approvals_reviewer"):
                        return body["approvals_reviewer"] != "user"
                except (ValueError, AttributeError):
                    continue
    return False


class Session:
    def __init__(self, sid):
        self.id = sid
        self.title = self.cwd = self.path = ""
        self.updated = 0
        self.model = self.effort = ""
        self.state = IDLE
        self.waiting = False        # 有批准请求还没处理
        self.moved = 0.0            # 记录文件最后变化时间
        self._pos = None
        self._rest = b""

    def poll(self):
        """读新增内容，更新状态。"""
        try:
            st = os.stat(self.path)
        except OSError:
            return
        first = self._pos is None
        if first:
            self._pos = max(0, st.st_size - TAIL)
        elif st.st_size < self._pos:            # 文件被重写
            self._pos, self._rest = 0, b""
        if st.st_size > self._pos:
            with open(self.path, "rb") as f:
                f.seek(self._pos)
                data = f.read(st.st_size - self._pos)
            self._pos += len(data)
            lines = (self._rest + data).split(b"\n")
            self._rest = lines.pop()            # 可能是半行，留到下次
            for ln in lines:
                self._line(ln)
        self.moved = st.st_mtime
        if first:                               # 启动前的旧结果不算"未读"
            if self.state in (DONE, ERROR):
                self.state = IDLE
            elif self.state == WORK and time.time() - st.st_mtime > STALE:
                self.state = IDLE

    def _line(self, ln):
        if b'"event_msg"' not in ln[:200]:
            return
        try:
            body = json.loads(ln).get("payload") or {}
            kind = body.get("type")
            if kind == "thread_settings_applied":
                cfg = body.get("thread_settings") or {}
                self.model = cfg.get("model") or self.model
                self.effort = cfg.get("reasoning_effort") or self.effort
        except (ValueError, AttributeError):
            return
        if kind == "task_complete" and self.state == ERROR:
            return                              # 出错后也会收尾，保留红灯
        if kind in MARKS:
            self.state = MARKS[kind]
            self.waiting = False

    @property
    def light(self):
        if self.waiting:
            return WAIT
        if self.state == WORK and time.time() - self.moved > STALE:
            return UNKNOWN
        return self.state

    def seen(self):
        if self.state in (DONE, ERROR):
            self.state = IDLE


class Watcher:
    def __init__(self, store, home=HOME):
        self.home, self.store = Path(home), Path(store)
        self.slots = [None] * SLOTS
        self.error = ""
        self._levels = None
        try:
            saved = json.loads(self.store.read_text("utf-8"))
        except (OSError, ValueError):
            saved = []
        self._saved = (list(saved) + [None] * SLOTS)[:SLOTS] if isinstance(saved, list) else [None] * SLOTS

    def _threads(self):
        db = (self.home / "state_5.sqlite").as_posix()
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1)
        try:
            return con.execute(
                "select id, coalesce(nullif(name,''), title), cwd, rollout_path, updated_at, "
                "model, reasoning_effort "
                "from threads where archived=0 and source not like '%subagent%' "
                "order by updated_at desc limit 40").fetchall()
        finally:
            con.close()

    def refresh(self):
        """更新会话列表。位置固定，只有出现新会话时才替换最旧的空闲位。"""
        try:
            rows = self._threads()
            self.error = ""
        except sqlite3.Error as e:
            self.error = f"读不到 Codex 会话：{e}"
            return
        info = {r[0]: r for r in rows}
        before = [s and s.id for s in self.slots]
        for i, s in enumerate(self.slots):
            if s and s.id not in info and not s.waiting and s.state != WORK:
                self.slots[i] = None            # 已归档、删除或很久没用
        for i, sid in enumerate(self._saved):   # 恢复上次的位置
            if sid in info and self.slots[i] is None:
                self.slots[i] = Session(sid)
        self._saved = [None] * SLOTS
        have = {s.id for s in self.slots if s}
        for row in rows[:SLOTS]:
            if row[0] in have:
                continue
            i = self._free(row[4])
            if i is None:
                continue
            self.slots[i] = Session(row[0])
            have.add(row[0])
        for s in self.slots:
            if s and s.id in info:
                _, title, cwd, path, s.updated, model, effort = info[s.id]
                s.model, s.effort = s.model or model or "", s.effort or effort or ""
                s.title = " ".join((title or "未命名").split())
                s.cwd, s.path = (cwd or "").replace("\\\\?\\", ""), path or ""
        ids = [s and s.id for s in self.slots]
        if ids != before:
            self.store.write_text(json.dumps(ids), "utf-8")

    def _free(self, newer_than):
        if None in self.slots:
            return self.slots.index(None)
        old = [(s.updated, i) for i, s in enumerate(self.slots)
               if s.light == IDLE and s.updated < newer_than]
        return min(old)[1] if old else None

    def levels(self, model):
        """模型支持的推理档位；查不到返回 None。"""
        if self._levels is None:
            self._levels = {}
            for name in ("models_cache.json", "models_cache.codex_work_desktop.json"):
                try:
                    data = json.loads((self.home / name).read_text("utf-8"))
                    for m in data.get("models", []):
                        self._levels[m["slug"]] = {x["effort"] for x in m["supported_reasoning_levels"]}
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    continue
        return self._levels.get(model)

    def poll(self):
        for s in self.slots:
            if s:
                s.poll()

    def get(self, sid):
        return next((s for s in self.slots if s and s.id == sid), None)
