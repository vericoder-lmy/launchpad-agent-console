# -*- coding: utf-8 -*-
"""只读检测：Codex 和 Claude 侧栏里的会话顺序，和灯板用的顺序对照。双击「检测会话顺序.bat」运行。
不切窗口、不点按钮、不联网。只记侧栏，不记聊天内容。结果写到 data/session_order.txt，里面有会话标题。
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import actions  # noqa: E402
import apps     # noqa: E402
import codex_watch  # noqa: E402

OUT = ROOT / "data" / "session_order.txt"
FIELDS = ("CurrentName", "CurrentHelpText", "CurrentAriaRole", "CurrentAriaProperties", "CurrentItemStatus", "CurrentClassName")


def reader():
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    desk = apps.Desk(start=False)
    desk.err = comtypes.COMError
    desk.mod = comtypes.client.GetModule("UIAutomationCore.dll")
    desk.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=desk.mod.IUIAutomation)
    return desk


def get(el, field, err):
    try:
        return getattr(el, field)
    except (err, OSError):
        return None


def inside(rect, edge):
    """整个在侧栏里。聊天区和包住整个窗口的大框都不算。"""
    return rect is not None and rect.right > rect.left and rect.right <= edge + 4


def rows_in(desk, hwnd, edge):
    found = desk.uia.ElementFromHandle(hwnd).FindAll(4, desk.uia.CreateTrueCondition())
    for i in range(found.Length):
        el = found.GetElement(i)
        r = get(el, "CurrentBoundingRectangle", desk.err)
        if not inside(r, edge):
            continue
        kind = get(el, "CurrentControlType", desk.err)
        text = [" ".join(str(get(el, f, desk.err) or "").split())[:160] for f in FIELDS]
        if any(text[:5]):
            yield f"{i}\t类型={kind}\ty={r.top}\t" + "\t".join(f"{f[7:]}={t}" for f, t in zip(FIELDS, text) if t)


def started(path):
    """会话记录里最近一次开始干活（也就是你发消息）的时间。"""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - codex_watch.TAIL))
            lines = f.read().split(b"\n")
    except OSError:
        return "读不到"
    for ln in reversed(lines):
        if b'"task_started"' in ln:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if (d.get("payload") or {}).get("type") == "task_started":
                return str(d.get("timestamp"))
    return "没找到"


def codex(desk):
    w = codex_watch.Watcher()
    w.refresh()
    yield "== Codex：灯板的 8 格（刚启动时的排法）=="
    yield from (f"{i}\t{s.title[:50] if s else '空'}" for i, s in enumerate(w.slots, 1))
    con = sqlite3.connect(f"file:{(codex_watch.HOME / 'state_5.sqlite').as_posix()}?mode=ro", uri=True, timeout=2)
    try:
        cols = [r[1] for r in con.execute("pragma table_info(threads)")]
        pick = [c for c in ("title", "name", "updated_at", "created_at", "archived", "source", "rollout_path") if c in cols]
        rows = [dict(zip(pick, r)) for r in con.execute(f"select {','.join(pick)} from threads order by updated_at desc limit 40")]
    finally:
        con.close()
    yield "\n== Codex：数据库里最近的 40 个 ==\n字段：" + " ".join(cols)
    names = set()
    for r in rows:
        path = r.pop("rollout_path", "")
        title = " ".join(str(r.pop("name", "") or r.get("title") or "").split())
        r.pop("title", None)
        names.add(title[:20])
        yield f"{title[:50]}\t发消息={started(path)}\t" + "\t".join(f"{k}={str(v)[:60]}" for k, v in r.items())
    yield "\n== Codex：侧栏从上到下 =="
    hwnd = actions._window(apps.EXE["codex"])
    if not hwnd or actions.u32.IsIconic(hwnd):
        yield "Codex 窗口没有打开，或者最小化了"
        return
    for _ in range(4):                  # 第一次读可能还没准备好
        root = desk.uia.ElementFromHandle(hwnd)
        box = root.CurrentBoundingRectangle
        lines = list(rows_in(desk, hwnd, box.left + (box.right - box.left) * .32))
        if len(lines) > 15:
            break
        desk.poked = -99
        desk._poke(hwnd)
        time.sleep(1)
    yield from (("* " if any(n and n in x for n in names) else "  ") + x for x in lines)


def claude(desk):
    hwnd = actions._window(apps.EXE["claude"])
    if not hwnd or actions.u32.IsIconic(hwnd):
        yield "== Claude 窗口没有打开，或者最小化了 =="
        return
    links = []
    for _ in range(5):
        links = desk.links("claude", hwnd)
        if links:
            break
        desk.poked = -99                # 叫它打开界面信息，等它准备好
        desk._poke(hwnd)
        time.sleep(1)
    rects = [get(x, "CurrentBoundingRectangle", desk.err) for _, x in links]
    edge = max((r.right for r in rects if r), default=0)
    yield "== Claude：窗口标题 " + actions.title(hwnd)
    if edge <= 0:
        yield "没读到侧栏里的会话，请展开侧栏"
        return
    yield "== Claude：程序现在认的会话，前 8 个对应 8 盏灯 =="
    yield from (f"{i}\t{name}" for i, (name, _) in enumerate(links, 1))
    yield "\n== Claude：侧栏从上到下 =="
    yield from rows_in(desk, hwnd, edge)
    yield "\n== Claude：名字里带停止的按钮 =="
    names = [" ".join((get(b, "CurrentName", desk.err) or "").split()) for b in desk._all(hwnd, apps.BUTTON)]
    yield from (n[:80] for n in names if n.lower().startswith(("stop", "停止")))


def main():
    print("正在读 Codex 和 Claude 的侧栏，大约十几秒……")
    desk, lines = reader(), [time.strftime("%Y-%m-%d %H:%M:%S")]
    for name, part in (("Codex", codex), ("Claude", claude)):
        try:
            for x in part(desk):
                lines.append(x)
            print(f"  {name} 读完了")
        except Exception as e:          # 一边读不到，不影响另一边
            lines.append(f"{name} 出错：{e!r}")
            print(f"  {name} 没读完：{e!r}")
        lines.append("")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", "utf-8")
    print("好了。结果在 data\\session_order.txt")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
