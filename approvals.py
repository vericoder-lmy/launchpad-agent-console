# -*- coding: utf-8 -*-
"""批准请求：本机接口、排队、危险判断；还把当前灯光推给设置网页。只监听 127.0.0.1，并校验令牌。"""
import hmac
import json
import re
import secrets
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DANGER = re.compile(
    r"\brm\b|\brmdir\b|\bdel\b|\berase\b|\brd\b|remove-item|\bri\b|\bformat\b|diskpart|mkfs|\bdd\b"
    r"|push\b.*(--force|\s-f\b|--delete)|reset\s+--hard|clean\s+-\w*f|branch\s+-D"
    r"|\breg(\.exe)?\s+(add|delete)|hk(lm|cu):|set-executionpolicy|\bsudo\b|runas|shutdown|taskkill|stop-process"
    r"|drop\s+(table|database)|truncate\s+table|delete\s+from"
    r"|invoke-expression|\biex\b|\|\s*(ba|z)?sh\b|encodedcommand|\*\*\* delete file", re.I)


class Request:
    def __init__(self, data):
        self.session = str(data.get("session_id") or "")
        self.tool = str(data.get("tool_name") or "未知工具")
        self.cwd = str(data.get("cwd") or "")
        inp = data.get("tool_input")
        inp = inp if isinstance(inp, dict) else {"input": inp}
        self.reason = str(inp.get("description") or "")
        cmd = inp.get("command")
        if isinstance(cmd, list):
            cmd = " ".join(map(str, cmd))
        self.text = str(cmd) if cmd else json.dumps(inp, ensure_ascii=False, indent=2)
        self.danger = bool(DANGER.search(self.text))
        self.born = time.monotonic()
        self.result = None              # allow / deny / none
        self.done = threading.Event()

    def finish(self, result):
        if not self.done.is_set():
            self.result = result
            self.done.set()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False         # Windows 上设为 True 会让两个程序同时占用端口
    daemon_threads = True


class Approvals:
    def __init__(self, port, wait):
        self.wait = wait
        self.token = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.queue = []
        self.quit = threading.Event()
        self.lights = lambda: {}        # 主程序换成 App.snapshot
        self.pace = list                # 主程序换成灯板最近每一帧的时间
        self.auto = lambda data: False  # 主程序换成 App.auto：Codex 会自己审的请求不用管
        self.viewers = 0                # 正在看实时灯光的网页数
        self.server = Server(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def pending(self):
        with self.lock:
            return [r for r in self.queue if not r.done.is_set()]

    def close(self):
        for r in self.pending():
            r.finish("none")            # 交还给 Codex
        time.sleep(0.2)
        self.server.shutdown()
        self.server.server_close()

    def _wait(self, req, sock):
        """等结果。Codex 那边取消了（连接断开）就作废，避免之后误批。"""
        end = req.born + self.wait
        while not req.done.wait(0.2):
            if time.monotonic() > end:
                req.finish("none")
            elif select.select([sock], [], [], 0)[0]:
                try:
                    gone = not sock.recv(1, socket.MSG_PEEK)
                except OSError:
                    gone = True
                if gone:
                    req.finish("none")
        return req.result

    def _handler(outer):
        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code, body):
                raw = json.dumps(body).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass

            def _allowed(self):
                return hmac.compare_digest(self.headers.get("X-Token", "").encode(), outer.token.encode())

            def do_GET(self):
                """/lights：一行一份灯光，有变化就发，没变化每秒发一次。/pace：最近每一帧的时间。"""
                if not self._allowed():
                    return self._reply(403, {})
                if self.path == "/pace":
                    return self._reply(200, outer.pace())
                if self.path != "/lights":
                    return self._reply(404, {})
                with outer.lock:
                    outer.viewers += 1
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    last, sent = None, 0
                    while not outer.quit.is_set():
                        now, data = time.monotonic(), outer.lights()
                        if data != last or now - sent > 1:
                            self.wfile.write(json.dumps(data).encode() + b"\n")
                            last, sent = data, now
                        time.sleep(.02)
                except OSError:
                    pass                    # 网页关了
                finally:
                    with outer.lock:
                        outer.viewers -= 1

            def do_POST(self):
                if not self._allowed():
                    return self._reply(403, {})
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 4_000_000:
                        return self._reply(413, {})
                    data = json.loads(self.rfile.read(n) or b"{}")
                    if self.path == "/quit":
                        outer.quit.set()
                        return self._reply(200, {"ok": True})
                    if self.path != "/codex/permission":
                        return self._reply(404, {})
                    req = Request(data)
                except (ValueError, AttributeError):
                    return self._reply(400, {})
                if outer.auto(data):
                    return self._reply(200, {"behavior": "none"})     # 不表态，Codex 接着自己审
                with outer.lock:
                    outer.queue.append(req)
                try:
                    result = outer._wait(req, self.connection)
                finally:
                    with outer.lock:
                        outer.queue.remove(req)
                self._reply(200, {"behavior": result})

            def log_message(self, *a):
                pass
        return Handler
