# -*- coding: utf-8 -*-
"""控制台正在运行、设备插着时，核对网页显示的灯和设备真实的灯是否一致，并截图。只看，不改设置，不按键。
python tests/live_check.py
"""
import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import aiohttp

from web_check import EDGE, ROOT


def cpu():
    """控制台主程序用掉的 CPU 秒数。"""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"name='pythonw.exe'\" | ? { $_.CommandLine -match 'launchpad-ai.main' }"
                          " | % { ($_.KernelModeTime + $_.UserModeTime) / 1e7 }"], capture_output=True, text=True).stdout
    return float(out.strip() or 0)


async def main():
    tmp = Path(tempfile.mkdtemp())
    run = json.loads((ROOT / "data" / "runtime.json").read_text("utf-8"))
    req = urllib.request.Request(f"http://127.0.0.1:{run['port']}/lights", headers={"X-Token": run["token"]})
    srv = subprocess.Popen([sys.executable, str(ROOT / "settings.py"), "--no-browser"], stdout=subprocess.PIPE, text=True)
    url = srv.stdout.readline().strip()
    edge = subprocess.Popen([str(EDGE), "--headless=new", "--remote-debugging-port=9378", "--no-first-run",
                             f"--user-data-dir={tmp}", "--no-proxy-server", "--disable-extensions", "--disable-sync",
                             "--disable-features=msImplicitSignin", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as s:
            for _ in range(40):
                try:
                    async with s.get("http://127.0.0.1:9378/json") as r:
                        page = next(p for p in await r.json(content_type=None) if p["url"] == "about:blank")
                        break
                except (aiohttp.ClientError, StopIteration):
                    await asyncio.sleep(.25)
            async with s.ws_connect(page["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                n = 0

                async def cmd(method, **params):
                    nonlocal n
                    n += 1
                    await ws.send_json({"id": n, "method": method, "params": params})
                    while (d := await ws.receive_json()).get("id") != n:
                        pass
                    return d.get("result", d)

                async def js(code):
                    r = await cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
                    return r["result"].get("value")

                await cmd("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
                await cmd("Page.navigate", url=url)
                for _ in range(50):         # 电脑忙时打开得慢
                    await asyncio.sleep(.3)
                    if await js("typeof live!=='undefined'&&!!live"):
                        break
                await asyncio.sleep(1)
                print("状态:", await js("document.querySelector('#status').textContent"))
                await js("window.GOT=new Map();{const t=take;take=d=>{t(d);if(d.hex)GOT.set(d.hex,1)}}")
                a, t0 = cpu(), time.monotonic()
                direct = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5)
                sent = []
                end = time.monotonic() + 6
                while time.monotonic() < end:
                    sent.append(json.loads(direct.readline())["hex"])
                    await asyncio.sleep(0)
                direct.close()
                await asyncio.sleep(.3)
                got = set(json.loads(await js("JSON.stringify([...GOT.keys()])")))
                b, t1 = cpu(), time.monotonic()
                kinds = set(sent)
                print(f"6 秒内设备换了 {len(kinds)} 种画面，网页收到其中 {len(kinds & got)} 种")
                print(f"控制台 CPU：{(b - a) / (t1 - t0) * 100:.1f}%（占一个核）")
                r = await cmd("Page.captureScreenshot", format="png")
                (ROOT / "docs" / "web_live.png").write_bytes(base64.b64decode(r["data"]))
    finally:
        edge.kill()
        srv.kill()
        edge.wait()
        await asyncio.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
