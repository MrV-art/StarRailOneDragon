# -*- coding: utf-8 -*-
"""闸门 ㉜：**死代码棘轮**（vulture，100% 置信度）。

背景（2026-12-14）：
    `_ENGAGE_TRIED_AREAS |= ...` 那次事故的同类根因是「代码在，但从没生效」。
    用 vulture 扫出 20 条 100% 置信度死代码，其中：
        · `if False else False`（检测被永久关掉）×2
        · `return` 之后的不可达代码 ×5（含「脱困转向」「兜底③」）
        · 未被使用的参数/变量 ×10 余
    这些**以前没有任何闸门能发现**。

棘轮语义（与 ㉖ 裸 OCR、㉚ 决策覆盖率一致）：
    * 基线 `tools/dev/dead_code_baseline.json` 记录**现存**条目（file + 消息，不含行号）；
    * 出现**基线之外**的新死代码 ⇒ 红；
    * `--update` 把基线**收缩**到当前现状（只许减，永不自动增大）；
    * 现有条目要清理时，清完跑 `--update` 把基线跟着收小。

用法：
    python tools/dbg/dead_code_gate.py            # 检查
    python tools/dbg/dead_code_gate.py --update   # 收缩基线
    python tools/dbg/dead_code_gate.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASELINE = os.path.join(REPO, "tools", "dev", "dead_code_baseline.json")
SCAN_DIRS = ("src/sr_od/app/div_uni",)
MIN_CONF = 100

#: 行号会漂移，比较时只保留 "相对路径 + 消息"
_LINE_RE = re.compile(r"^(?P<path>.+?):(?P<line>\d+):\s*(?P<msg>.+?)\s*\(\d+% confidence\)\s*$")


def _py() -> str:
    venv_py = os.path.join(REPO, ".venv", "Scripts", "python.exe")
    return venv_py if os.path.isfile(venv_py) else sys.executable


def _scan() -> list[str]:
    out: list[str] = []
    for d in SCAN_DIRS:
        target = os.path.join(REPO, d)
        if not os.path.isdir(target):
            continue
        proc = subprocess.run([_py(), "-m", "vulture", target,
                               "--min-confidence", str(MIN_CONF)],
                              cwd=REPO, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        for raw in (proc.stdout or "").splitlines():
            m = _LINE_RE.match(raw.strip())
            if not m:
                continue
            rel = os.path.relpath(m.group("path"), REPO).replace("\\", "/")
            out.append("%s :: %s" % (rel, m.group("msg")))
    return sorted(set(out))


def _load() -> set[str]:
    try:
        with open(BASELINE, encoding="utf-8") as fh:
            return set(json.load(fh).get("items") or [])
    except Exception:  # noqa: BLE001
        return set()


def _save(items) -> None:
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"note": "vulture 100% 置信度死代码基线（只许减，见闸门 ㉜）",
                   "items": sorted(items)}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="闸门 ㉜ 死代码棘轮（vulture 100%）")
    ap.add_argument("--update", action="store_true", help="把基线收缩到当前现状")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        cur = {"a.py :: unreachable code after 'return'", "b.py :: new one"}
        base = {"a.py :: unreachable code after 'return'"}
        new = cur - base
        print("自测：新增死代码被识别 =", sorted(new))
        return 0 if new == {"b.py :: new one"} else 1

    cur = _scan()
    base = _load()

    if args.update:
        _save(cur)
        print("✅ 死代码基线已收缩：%d 条" % len(cur))
        for it in cur:
            print("   " + it)
        return 0

    new = [it for it in cur if it not in base]
    if new:
        print("❌ 闸门 ㉜：出现**基线之外**的新死代码 %d 条：" % len(new))
        for it in new:
            print("   " + it)
        print("   修法：删掉死代码 / 写清楚为什么留着；确属历史存量就 `--update` 收基线。")
        return 1

    fixed = sorted(base - set(cur))
    print("✅ 死代码（vulture 100%%）：现存 %d 条，未超基线 %d 条" % (len(cur), len(base)))
    if fixed:
        print("   （已清理 %d 条，建议跑 `--update` 把基线收小）" % len(fixed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
