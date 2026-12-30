# -*- coding: utf-8 -*-
"""网页设置：双击「网页设置.bat」启动。只监听本机，并用一次性令牌校验。
网页关掉约 3 分钟后自动退出。实时灯光由控制台主程序提供，这里只转发。
"""
import hmac
import http.client
import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import keymap
import wallpaper as wp

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("LAUNCHPAD_DATA") or ROOT / "data")
KEYFILE, LOOKFILE = DATA / "keymap.json", DATA / "look.json"
ART = [ROOT / "assets" / n for n in ("photo.webp", "launchpad.webp")]     # 自己做了真机照片就用照片，没有就用画的
LOCK = threading.Lock()


def console():
    """控制台主程序的端口和令牌。没在运行时抛异常。"""
    run = json.loads((DATA / "runtime.json").read_text("utf-8"))
    return run["port"], run["token"]


def running():
    """控制台主程序是否在运行。"""
    try:
        with socket.create_connection(("127.0.0.1", console()[0]), .3):
            return True
    except (OSError, ValueError, KeyError):
        return False


def state():
    note = ""
    try:
        keys = keymap.load(KEYFILE)
    except (OSError, ValueError, TypeError) as e:
        keys, note = keymap.defaults(), f"原来的按键设置读不出来（{e}），下面显示的是默认布局"
    return {
        "groups": [[g, [{"id": a, "name": n, "color": c, "tip": t, "value": a in keymap.NEED_VALUE}
                        for a, n, c, t in items]] for g, items in keymap.GROUPS],
        "keys": keys, "defaults": keymap.defaults(), "look": wp.load_look(LOOKFILE), "note": note,
        "walls": [{"id": w[0], "name": w[1], "family": w[2]} for w in wp.WALLS], "running": running(),
        "states": wp.STATES, "when": wp.WHEN, "sets": wp.SETS,
    }


def page():
    """把 web 文件夹里的结构、样式、脚本、软件标志拼成一个网页。"""
    read = lambda name: (ROOT / "web" / name).read_text("utf-8")
    logos = {p.stem: p.read_text("utf-8") for p in sorted((ROOT / "web" / "logos").glob("*.svg"))}
    js = "const LOGOS=" + json.dumps(logos).replace("</", "<\\/") + ";\n" + read("lights.js") + read("page.js")
    return read("page.html").replace("/*CSS*/", read("style.css")).replace("/*JS*/", js).encode()


def set_look(body):
    with LOCK:
        look = wp.load_look(LOOKFILE)
        if "wallpaper" in body:
            if body["wallpaper"] not in wp.BY_ID:
                raise ValueError("没有这个壁纸")
            if "app" not in body:
                look["wallpaper"] = body["wallpaper"]
            elif body["app"] in wp.AGENTS:
                look["apps"][body["app"]] = body["wallpaper"]
            else:
                raise ValueError("没有这个软件")
        if "states" in body:                # 一个软件的全部状态一起换
            app, states = body.get("app"), body["states"]
            if app not in wp.AGENTS or wp.clean_states(app, states) != states:
                raise ValueError("没有这个软件、状态或壁纸")
            look["states"][app] = states
        if "split" in body:
            look["split"] = body["split"] is True
        if "board" in body:
            look["board"] = body["board"] is True
        if "enabled" in body:
            look["enabled"] = [w[0] for w in wp.WALLS if w[0] in body["enabled"]]
            if not look["enabled"]:
                raise ValueError("至少保留一个壁纸参与切换")
        if "brightness" in body:
            look["brightness"] = max(5, min(127, int(body["brightness"])))
        if "speed" in body:
            look["speed"] = wp.clean_speed(body["speed"])
        wp.save_look(LOOKFILE, look)
        return look


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, port=0):
        self.token = secrets.token_urlsafe(18)
        self.seen = time.monotonic()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}/?t={self.token}"


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            pass

    def _allowed(self, token):
        host = f"127.0.0.1:{self.server.server_address[1]}"
        return self.headers.get("Host") == host and hmac.compare_digest(token.encode(), self.server.token.encode())

    def _lights(self):
        """把控制台的实时灯光逐行转发给网页；控制台没运行就隔一会儿再试。"""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while True:
                try:
                    port, token = console()
                    con = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    con.request("GET", "/lights", headers={"X-Token": token})
                    res = con.getresponse()
                    lines = iter(res.readline, b"") if res.status == 200 else ()
                except (OSError, ValueError, KeyError, http.client.HTTPException):
                    res, lines = None, ()
                try:
                    while line := next(iter(lines), b""):
                        self.server.seen = time.monotonic()
                        self.connection.sendall(line)
                except TimeoutError:
                    pass
                finally:
                    if res:
                        res.close()
                self.server.seen = time.monotonic()
                self.connection.sendall(b'{"off":1}\n')
                time.sleep(1.5)
        except OSError:
            pass                            # 网页关了

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            if not self._allowed(query[2:] if query.startswith("t=") else ""):
                return self._reply(403, "页面已过期，请重新双击「网页设置.bat」。".encode(), "text/plain")
            return self._reply(200, page(), "text/html")
        if not self._allowed(self.headers.get("X-Token", "")):
            return self._reply(403, {"error": "页面已过期，请重新双击「网页设置.bat」"})
        self.server.seen = time.monotonic()
        if path == "/api/state":
            return self._reply(200, state())
        if path == "/api/lights":
            return self._lights()
        if path == "/api/photo":
            return self._reply(200, next(p for p in ART if p.exists()).read_bytes(), "image/webp")
        if path == "/api/ping":
            return self._reply(200, {"running": running(), "look": wp.load_look(LOOKFILE)})
        if path.startswith("/api/wall/") and path[10:] in wp.BY_ID:
            return self._reply(200, wp.frames(path[10:], 20))
        self._reply(404, {"error": "没有这个地址"})

    def do_POST(self):
        if not self._allowed(self.headers.get("X-Token", "")):
            return self._reply(403, {"error": "页面已过期，请重新双击「网页设置.bat」"})
        self.server.seen = time.monotonic()
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("内容太大")
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/keys":
                keymap.save(body, KEYFILE)
                return self._reply(200, {"keys": keymap.load(KEYFILE), "running": running()})
            if self.path == "/api/look":
                return self._reply(200, {"look": set_look(body), "running": running()})
            self._reply(404, {"error": "没有这个地址"})
        except (ValueError, TypeError, AttributeError) as e:
            self._reply(400, {"error": str(e)})
        except OSError as e:
            self._reply(500, {"error": f"保存失败：{e}"})

    def log_message(self, *a):
        pass


def version():
    """程序文件的修改时间。更新过程序后，旧的设置程序不能再写设置，否则会丢掉它不认识的内容。"""
    return [(ROOT / n).stat().st_mtime_ns for n in ("settings.py", "wallpaper.py", "keymap.py")]


def main():
    DATA.mkdir(exist_ok=True)
    born = version()
    srv = Server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if "--no-browser" in sys.argv:
        print(srv.url, flush=True)
    else:
        webbrowser.open(srv.url)
    while time.monotonic() - srv.seen < 180 and version() == born:
        time.sleep(2)


if __name__ == "__main__":
    main()
