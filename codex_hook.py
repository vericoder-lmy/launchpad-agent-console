# -*- coding: utf-8 -*-
"""Codex 的 PermissionRequest hook：把请求交给控制台，等按键结果。
任何异常都输出 {}（不表态），由 Codex 弹出它自己的审批窗口，绝不自动批准。
"""
import json
import sys
import urllib.request
from pathlib import Path


def main():
    out = {}
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        run = json.loads((Path(__file__).parent / "data" / "runtime.json").read_text("utf-8"))
        req = urllib.request.Request(
            f"http://127.0.0.1:{int(run['port'])}/codex/permission",
            data=json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Token": run["token"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 不走系统代理
        with opener.open(req, timeout=int(run["wait"]) + 10) as r:
            behavior = json.loads(r.read().decode("utf-8")).get("behavior")
        if behavior in ("allow", "deny"):
            decision = {"behavior": behavior}
            if behavior == "deny":
                decision["message"] = "用户在 Launchpad 上拒绝了这个操作。"
            out = {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}
    except Exception:
        out = {}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
