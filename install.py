# -*- coding: utf-8 -*-
"""给 Codex 追加 / 移除批准 hook。只动自己那一条，改之前先备份。
python install.py            安装
python install.py --remove   移除
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "codex_hook.py"
FILE = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "hooks.json"
EVENT = "PermissionRequest"


def mine(group):
    return any(HOOK.name in str(h.get("command", "")) for h in group.get("hooks", []))


def updated(cfg, remove=False):
    hooks = cfg.setdefault("hooks", {})
    groups = [g for g in hooks.get(EVENT, []) if not mine(g)]
    if not remove:      # 放在最后，不改变已有 hook 的位置
        groups.append({"hooks": [{"type": "command", "command": f'& "{sys.executable}" "{HOOK}"',
                                  "timeout": 180}]})
    if groups:
        hooks[EVENT] = groups
    else:
        hooks.pop(EVENT, None)
    return cfg


def main():
    old = FILE.read_text("utf-8-sig") if FILE.exists() else "{}"
    new = json.dumps(updated(json.loads(old), "--remove" in sys.argv), ensure_ascii=False, indent=2) + "\n"
    if json.loads(old) == json.loads(new):
        return print("没有需要改动的地方")
    if FILE.exists():
        bak = FILE.with_name(f"hooks.json.bak-launchpad-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(FILE, bak)
        print("备份:", bak)
    tmp = FILE.with_suffix(".json.tmp-launchpad")
    tmp.write_text(new, "utf-8")
    os.replace(tmp, FILE)
    print("已写入:", FILE)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
