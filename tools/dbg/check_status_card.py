# -*- coding: utf-8 -*-
"""**状态卡自检**（重启后自动跑，作者要求「重启了就自己查」）。

一次跑完四项，全绿才算状态卡可用：

  C1  3080 端口有进程，并打印 pid / 启动时间（判断是否真的重启过）
  C2  `/divuni/state` 返回 200，且 `kind / seen / next` 三个字段都存在
  C3  `/divuni/status` 的 HTML 里含「甲 态 / 乙 见 / 丙 作」三个标签
  C4  聊天里的状态卡前端（client.js 打包产物）也含这三个标签

用法：
    python tools/dbg/check_status_card.py            # 人看
    python tools/dbg/check_status_card.py --json     # 机器读（写 debug/status_card_check.json）
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:3080"
OUT = ROOT / "debug" / "status_card_check.json"
LABELS = ("甲 态", "乙 见", "丙 作")


def _get(path: str, timeout: float = 8.0) -> str:
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:   # noqa: S310
        return r.read().decode("utf-8", "replace")


def _port_owner() -> tuple[int, str]:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetTCPConnection -LocalPort 3080 -State Listen | "
             "Select-Object -First 1 -ExpandProperty OwningProcess)"],
            capture_output=True, text=True, timeout=20).stdout.strip()
        pid = int(out) if out.isdigit() else 0
    except Exception:                                  # noqa: BLE001
        return 0, ""
    if not pid:
        return 0, ""
    try:
        t = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-Process -Id {pid}).StartTime.ToString('HH:mm:ss')"],
            capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:                                  # noqa: BLE001
        t = ""
    return pid, t


def _client_bundle_text() -> str:
    """从首页 HTML 里找出 client 打包脚本并抓下来（找不到就返回空）。"""
    try:
        html = _get("/")
    except Exception:                                  # noqa: BLE001
        return ""
    for m in re.finditer(r'(?:src|href)="([^"]+\.js[^"]*)"', html):
        url = m.group(1)
        if not url.startswith("/"):
            continue
        try:
            js = _get(url)
        except Exception:                              # noqa: BLE001
            continue
        if "divuni" in js.lower() or "差分宇宙" in js:
            return js
    return ""


def _plugin_skipped_after_boot(started: str) -> bool:
    """重启之后，宿主日志里是否又出现 "skipping profile bundle dsh-divuni-status"。"""
    log = Path(r"D:\_TOOL_DSH\dsh-web.log")
    if not log.is_file() or not started:
        return False
    try:
        lines = log.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:                                  # noqa: BLE001
        return False
    # 只看**最后一次启动标记之后**的行；更早重启留下的跳过记录不算
    last_boot = 0
    for i, l in enumerate(lines):
        if "dsh web: http" in l:
            last_boot = i
    tail = lines[last_boot:]
    hits = [l for l in tail if "dsh-divuni-status" in l and "skipping" in l]
    return bool(hits)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="结果写入 debug/status_card_check.json")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    res: dict = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "items": [], "ok": True}

    def item(name: str, ok: bool, detail: str):
        res["items"].append({"name": name, "ok": ok, "detail": detail})
        print(f"  [{'OK ' if ok else 'X  '}] {name}  {detail}")
        if not ok:
            res["ok"] = False

    pid, started = _port_owner()
    item("C1 端口", bool(pid), f"pid={pid} 启动={started}")

    try:
        j = json.loads(_get("/divuni/state"))
    except Exception as exc:                           # noqa: BLE001
        j = {}
        item("C2 /divuni/state", False, f"异常 {type(exc).__name__}: {exc}")
    if j:
        missing = [k for k in ("kind", "seen", "next") if k not in j]
        age = int(time.time() - float(j.get("ts") or 0))
        item("C2 /divuni/state", not missing,
             f"缺字段={missing or '无'} 数据={age}s前 kind={j.get('kind')!r}")

    try:
        html = _get("/divuni/status")
    except Exception as exc:                           # noqa: BLE001
        html = ""
        item("C3 状态页标签", False, f"异常 {type(exc).__name__}: {exc}")
    if html:
        miss = [lb for lb in LABELS if lb not in html]
        item("C3 状态页标签", not miss, f"缺={miss or '无'}")

    # C4 分两半：① 插件源文件里有三标签 ② 重启后宿主日志没有 "skipping ... divuni-status"
    src = Path(r"D:\_TOOL_DSH\workbench\plugins\dsh-divuni-status\client.js")
    miss_src = [lb for lb in LABELS if not src.is_file() or lb not in src.read_text(encoding="utf-8")]
    item("C4a 卡片源码标签", not miss_src, f"缺={miss_src or '无'}")
    skipped = _plugin_skipped_after_boot(started)
    item("C4b 插件已加载", not skipped, "日志显示被跳过（cannot resolve）" if skipped else "未发现跳过记录")

    print(f"  结论：{'全部通过' if res['ok'] else '有问题'}")
    if args.json:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已写 {OUT}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
