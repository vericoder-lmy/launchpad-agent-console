# -*- coding: utf-8 -*-
"""用无界面 Edge 实际操作设置网页并截图（数据放临时目录，灯光由假控制台提供）。需要 aiohttp。
python tests/web_check.py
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
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import keymap  # noqa: E402
import main as console  # noqa: E402
import wallpaper as wp  # noqa: E402
from approvals import Approvals  # noqa: E402
from codex_watch import DONE, ERROR, IDLE, WAIT, WORK  # noqa: E402

EDGE = next(p for p in (Path(os.environ[k]) / r"Microsoft\Edge\Application\msedge.exe"
                        for k in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())


class FakePad:
    """按真实规则配出一帧灯光，不碰真的设备。"""
    online, stuck, hit, mode = True, False, (0, 0), "codex"
    look = {"brightness": 100, "wallpaper": "breathe", "speed": 1.0, "split": False, "board": False, "apps": {},
            "states": {a: {} for a in wp.AGENTS}}
    freeze = None

    def doing(self, now):
        return [WORK]

    @property
    def board(self):
        return self.look["board"]

    @property
    def pad(self):
        return self

    @property
    def shown(self):
        if self.freeze:
            return self.freeze
        t = time.monotonic()
        f = {99: console.state_light(WORK, t), **wp.render(self.look["wallpaper"], t, .6)}
        for n, k in keymap.defaults().items():
            if k["color"] and not k["action"].startswith(("wall", "app", "session", "overview", "sys_voice", "force_send")):
                f[n] = wp.led(keymap.rgb255(k["color"]), .85)
        for n, s in zip(range(81, 89), (WORK, DONE, WAIT, IDLE, ERROR, IDLE)):
            f[n] = console.state_light(s, t, s == WORK)
        return f


async def main():
    tmp = Path(tempfile.mkdtemp())
    data = tmp / "data"
    data.mkdir()
    pad = FakePad()
    fake = Approvals(0, 5)
    fake.lights = lambda: console.App.snapshot(pad)
    (data / "runtime.json").write_text(json.dumps({"port": fake.port, "token": fake.token}))
    srv = subprocess.Popen([sys.executable, str(ROOT / "settings.py"), "--no-browser"], stdout=subprocess.PIPE,
                           env={**os.environ, "LAUNCHPAD_DATA": str(data)}, text=True)
    url = srv.stdout.readline().strip()
    edge = subprocess.Popen([str(EDGE), "--headless=new", "--remote-debugging-port=9377", "--no-first-run",
                             f"--user-data-dir={tmp / 'edge'}", "--no-proxy-server", "--disable-extensions",
                             "--disable-sync", "--disable-features=msImplicitSignin", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as s:
            for _ in range(40):
                try:
                    async with s.get("http://127.0.0.1:9377/json") as r:
                        page = next(p for p in await r.json(content_type=None) if p["url"] == "about:blank")
                        break
                except (aiohttp.ClientError, StopIteration):
                    await asyncio.sleep(.25)
            async with s.ws_connect(page["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                n, errors = 0, []

                async def cmd(method, **params):
                    nonlocal n
                    n += 1
                    await ws.send_json({"id": n, "method": method, "params": params})
                    while True:
                        d = await ws.receive_json()
                        if d.get("method") == "Runtime.exceptionThrown":
                            errors.append(d["params"]["exceptionDetails"].get("exception", {}).get("description"))
                        if d.get("id") == n:
                            return d.get("result", d)

                async def js(code):
                    r = await cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
                    if "exceptionDetails" in r:
                        errors.append(str(r["exceptionDetails"].get("exception", {}).get("description")))
                    return r["result"].get("value")

                async def size(w, h):
                    await cmd("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
                    await asyncio.sleep(.7)

                async def shot(name, full=False):
                    r = await cmd("Page.captureScreenshot", format="png", captureBeyondViewport=full)
                    (ROOT / "docs" / name).write_bytes(base64.b64decode(r["data"]))

                key = lambda k: js(f"document.querySelector('[data-n=\"{k}\"]').click()")
                text = "document.querySelector('%s').textContent"
                pick = lambda group, name: js(
                    f"[...document.querySelectorAll('.seg button')].find(b=>b.textContent==='{group}').click();"
                    f"[...document.querySelectorAll('.acts button')].find(b=>b.textContent==='{name}').click()")
                saved = lambda: json.loads((data / "keymap.json").read_text("utf-8"))
                looks = lambda: json.loads((data / "look.json").read_text("utf-8"))

                settle = lambda: js("(async()=>{for(let i=0;i<400&&(dirty||saving);i++)await wait(10)})()")

                await cmd("Runtime.enable")
                await size(1440, 900)
                await cmd("Page.navigate", url=url)
                await asyncio.sleep(4)
                print("状态:", await js(text % "#status"))
                print("WebGL:", await js("!!document.querySelector('#pad').getContext('webgl2')"),
                      "减少动画:", await js("matchMedia('(prefers-reduced-motion: reduce)').matches"))
                await shot("web_keys.png")

                mode = "document.querySelector('#mode .on').textContent+(document.querySelector('#behind').hidden?'':'，有说明')"
                print("灯板显示:", await js(mode))
                await js("document.querySelector('#mode [value=\"1\"]').click()")
                await asyncio.sleep(.4)
                print("网页上换成总览:", looks()["board"], await js(mode), "|", await js(text % "#status"))
                pad.look = {**pad.look, "board": True}
                await asyncio.sleep(1.8)
                await shot("web_board.png")
                pad.look = {**pad.look, "board": False}
                await asyncio.sleep(.4)
                print("灯板上按键换回后网页跟随:", await js(mode))

                # 灯光同步：固定几种颜色，看网页上按键中心是不是这个颜色
                want = {11: (127, 0, 0), 88: (0, 127, 0), 45: (60, 0, 127), 54: (0, 0, 0), 18: (127, 127, 0)}
                pad.freeze = {num: (3, *want.get(num, (0, 0, 0))) for num in console.LAMPS}
                pad.hit = (1, 45)
                await asyncio.sleep(.25)
                print("按下时有光圈:", await js("document.querySelector('[data-n=\"45\"]').classList.contains('hit')"))
                got = json.loads(await js("""(()=>{paint();const c=document.createElement('canvas'),p=document.querySelector('#pad');
                    c.width=c.height=p.width;const g=c.getContext('2d');g.drawImage(p,0,0);
                    return JSON.stringify(Object.fromEntries([11,88,45,54,18].map(n=>{const i=LAMPS.indexOf(n);
                    return[n,[...g.getImageData((GRID.x+i%9*GRID.p)*p.width|0,(GRID.y+(i/9|0)*GRID.p)*p.width|0,1,1).data].slice(0,3)]})))})()"""))
                for k, v in want.items():
                    print(f"  键 {k} 设备 {v} 网页 {got[str(k)]}")
                t0 = time.monotonic()
                pad.freeze = {num: (3, 127, 127, 127) for num in console.LAMPS}
                while await js("px[0]") < 200 and time.monotonic() - t0 < 3:
                    pass
                print(f"设备变灯到网页收到: {(time.monotonic() - t0) * 1000:.0f} 毫秒")
                pad.freeze = None
                print("切到后台再回来:", await js("""(async()=>{let h=true;Object.defineProperty(document,'hidden',{get:()=>h,configurable:true});
                    const go=()=>document.dispatchEvent(new Event('visibilitychange')),out=[];
                    go();await wait(300);out.push(link+' '+!!live);h=false;go();await wait(400);out.push(link+' '+!!live);return out.join(' → ')})()"""))

                await key(11)
                await pick("自定义", "填入文字")
                await asyncio.sleep(.5)
                print("没填内容:", await js(text % "#status"), "| 已写文件:", (data / "keymap.json").exists())
                await js("{const v=document.querySelector('#value');v.value='检查一下刚才的改动';v.dispatchEvent(new Event('input'))}")
                await key(12)
                await pick("自定义", "Codex 快捷键")
                await js("document.querySelector('#value').focus()")
                await cmd("Input.dispatchKeyEvent", type="rawKeyDown", modifiers=2 | 8, key="G", code="KeyG",
                          windowsVirtualKeyCode=71)
                print("录到快捷键:", await js("document.querySelector('#value').value"))
                await settle()
                print("自动保存:", await js(text % "#status"), saved()["11"], saved()["12"])
                await key(94)
                await pick("自定义", "空")
                print("提醒:", await js(text % "#warn"))
                await js("document.querySelector('#undo').click()")
                await settle()
                print("撤销后:", saved()["94"]["action"], "| 提醒:", repr(await js(text % "#warn")))
                await js("""{const d=new DataTransfer(),a=document.querySelector('[data-n="95"]'),b=document.querySelector('[data-n="96"]');
                    a.dispatchEvent(new DragEvent('dragstart',{dataTransfer:d}));b.dispatchEvent(new DragEvent('drop',{dataTransfer:d}))}""")
                await settle()
                print("拖动互换:", saved()["95"]["action"], saved()["96"]["action"])

                await js("document.querySelector('[data-tab=\"walls\"]').click()")
                await js("document.querySelector('[data-id=\"bloom\"] canvas').click()")
                await asyncio.sleep(.4)
                print("壁纸:", looks()["wallpaper"])
                pad.look = {**pad.look, "wallpaper": "bloom"}
                await js("{const v=document.querySelector('#speed');v.value=2;v.dispatchEvent(new Event('input'));v.dispatchEvent(new Event('change'))}")
                await asyncio.sleep(.4)
                print("速度:", looks()["speed"], await js(text % "#speedText"))
                await asyncio.sleep(1.8)
                pad.look = {**pad.look, "wallpaper": "flame", "brightness": 60}
                await asyncio.sleep(.4)
                print("设备上换壁纸后网页跟随:", await js("document.querySelector('.w.on').dataset.id+' '+document.querySelector('#brightnessText').textContent"))
                same = "[...document.querySelectorAll('.two button')].find(b=>b.textContent==='%s').click()"
                own = "document.querySelector('.who [data-app=\"%s\"]').click()"
                tiles = "[...document.querySelectorAll('.who button')].map(b=>b.innerText.replace(/\\s+/g,' ')+(b.className?'*':'')).join(' | ')"
                await js(same % "每个软件不同")
                await js("(async()=>{for(let i=0;i<400&&!document.querySelector('.who');i++)await wait(10)})()")
                pad.look = {**pad.look, "split": True}
                await js(own % "claude")
                await js("[...document.querySelectorAll('.seg button')].find(b=>b.textContent==='红橙').click()")
                await js("document.querySelector('[data-id=\"fire\"] canvas').click()")
                await asyncio.sleep(.4)
                print("单独设置:", looks()["split"], looks()["wallpaper"], looks()["apps"], "|", await js(text % "#status"))
                pad.look = {**pad.look, "apps": {"claude": "fire", "antigravity": "aurora"}}
                pad.mode = "claude"
                await asyncio.sleep(1.8)
                print("各软件的壁纸:", await js(tiles), "| 选中:", await js("document.querySelector('.w.on')?.dataset.id"))
                await shot("web_apps.png")
                # 每个状态不同的壁纸
                chip = "document.querySelector('.when [data-when=\"%s\"]').click()"
                chips = "[...document.querySelectorAll('.when button')].map(b=>b.innerText.replace(/\\s+/g,' ')+(b.className?'('+b.className+')':'')).join(' | ')"
                print("状态:", await js(chips))
                await js(chip % "work")
                print("默认打开的分类:", await js("document.querySelector('#walls .seg .on').textContent"), "| 没选时:", await js("document.querySelectorAll('.w.on').length"))
                await js("[...document.querySelectorAll('#walls .seg button')].find(b=>b.textContent==='状态').click()")
                await js("document.querySelector('[data-id=\"snake\"] canvas').click()")
                await asyncio.sleep(.4)
                print("选了贪吃蛇:", looks()["states"], "平时的没变:", looks()["apps"], "|", await js(text % "#status"))
                await js("document.querySelector('#suit').click()")
                await asyncio.sleep(.4)
                print("整套配套:", looks()["apps"], looks()["states"], "| 按钮亮:", await js("document.querySelector('#suit').className"))
                pad.look = {**pad.look, "apps": {**pad.look["apps"], **looks()["apps"]}, "states": looks()["states"]}
                await asyncio.sleep(1.6)
                print("状态:", await js(chips))
                await shot("web_states.png")
                await js("document.querySelector('#same').click()")
                await asyncio.sleep(.4)
                print("干活中改回同平时:", looks()["states"]["claude"], "| 按钮还在:", await js("!document.querySelector('#same').hidden"))
                pad.look = {**pad.look, "states": {**looks()["states"], "claude": {"done": "boom"}}}
                await asyncio.sleep(1.6)
                print("设备上换了以后:", await js(chips))
                await js("document.querySelector('.who [data-app=\"codex\"]').click()")
                pad.mode, pad.doing = "codex", lambda now: ["wait"]
                await asyncio.sleep(.3)
                print("Codex:", await js(chips), "| 文字放不下的:",
                      await js("[...document.querySelectorAll('.when button')].filter(b=>[...b.children].some(c=>c.offsetWidth>b.clientWidth-4)).length"))
                await shot("web_states5.png")
                pad.mode, pad.doing = "claude", lambda now: [WORK]
                await js(chip % "wait")
                print("等你批准默认选中:", await js("[...S.walls].find(w=>w.card&&w.card.classList.contains('on'))?.name||'(不在这一类里)'"), "| 分类:",
                      await js("document.querySelector('#walls .seg .on').textContent"))
                await js("[...document.querySelectorAll('#walls .seg button')].find(b=>b.textContent==='状态').click()")
                print("状态分类里:", await js("[...document.querySelectorAll('.w')].map(w=>w.innerText.trim()+(w.classList.contains('on')?'*':'')).join(' ')"))
                await js(chip % "error")
                await js("document.querySelector('.who [data-app=\"claude\"]').click()")
                print("Claude 没有出错，回到:", await js("document.querySelector('.when .on').dataset.when"))
                await js("document.querySelector('#same').click()")
                await asyncio.sleep(.4)
                print("全部同平时:", looks()["states"]["claude"])
                pad.look = {**pad.look, "states": looks()["states"]}
                await js(same % "统一壁纸")
                await asyncio.sleep(.4)
                print("改回统一:", looks()["split"], "单独的还记得:", looks()["apps"], "| 软件按钮:", await js("document.querySelectorAll('.who').length"))
                pad.look = {**pad.look, "split": False}
                await asyncio.sleep(1.5)
                await js("[...document.querySelectorAll('.seg button')].find(b=>b.textContent==='紫').click()")
                cv = "[...S.walls[0].cv.getContext('2d').getImageData(0,0,160,140).data].reduce((a,b)=>a+b)"
                a = await js(cv)
                await asyncio.sleep(.8)
                print("预览在动:", a != await js(cv))
                await shot("web_walls.png")
                print("预览每秒画几次:", await js("new Promise(r=>{let n=0;const f=thumbs;thumbs=()=>{n++;f()};setTimeout(()=>{thumbs=f;r(n/2)},2000)})"),
                      "| 画一次几毫秒:", await js("{const t=performance.now();for(let i=0;i<50;i++)thumbs();((performance.now()-t)/50).toFixed(2)}"))
                fps = "new Promise(r=>{let n=0,t=performance.now();(function f(){n++;performance.now()-t<1000?requestAnimationFrame(f):r(n)})()})"
                print("每秒帧数:", await js(fps))
                for w in (420, 1024, 1920):
                    await size(w, 1080 if w > 1000 else 860)
                    print(w, "宽，横向溢出:", await js("document.documentElement.scrollWidth-innerWidth"),
                          "纵向溢出:", await js("document.documentElement.scrollHeight-innerHeight"))
                    if w == 420:
                        await js("document.querySelector('[data-tab=\"edit\"]').click()")
                        await shot("web_phone.png")
                await size(1440, 900)
                fake.quit.set()
                await asyncio.sleep(2)
                print("控制台退出后:", await js(text % "#status"), "| 预览有颜色:", await js("px.some((v,i)=>i%4<3&&v>60)"))
                print("脚本错误:", errors)
    finally:
        edge.kill()
        srv.kill()
        edge.wait()
        await asyncio.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
