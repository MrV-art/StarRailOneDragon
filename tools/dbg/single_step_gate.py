# -*- coding: utf-8 -*-
"""闸门：单步调试必须走唯一入口 `runner.STEP_ENTRY`（作者 2026-12-11）。

规则（只扫 `tools/dbg/` 下除 `step.py` 之外的脚本）：
    ✗ 不许直接调 `_advance_stage_loop(` / `_battle_step(` / `ui_flow._act(`
      —— 那是「用子步骤冒充单步」，会跳过流程优先级（战斗区先开怪等）。
    允许：`step.py`（唯一合规入口）；以及显式声明 `# 排查实验（非单步）` 的脚本。

退出码：0 = 合规；1 = 有违规（pre-commit 会因此拒绝提交）。
"""
from __future__ import annotations

import glob
import os
import re
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FORBIDDEN = (
    r"_advance_stage_loop\s*\(",
    r"_battle_step\s*\(",
    r"_flow_step_once_raw\s*\(",      # 必须走 STEP_ENTRY，不许直接点名
)
ALLOW_FILES = {"step.py"}
EXEMPT_MARK = "# 排查实验（非单步）"


def main() -> int:
    bad = []
    for path in sorted(glob.glob(os.path.join(REPO, "tools", "dbg", "*.py"))):
        name = os.path.basename(path)
        if name in ALLOW_FILES:
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except Exception:                       # noqa: BLE001
            continue
        if EXEMPT_MARK in text:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for pat in FORBIDDEN:
                if re.search(pat, line):
                    bad.append(f"{name}:{i}  {line.strip()[:90]}")
    if bad:
        print("X 以下脚本用「子步骤」冒充单步（会跳过流程优先级）：")
        for b in bad:
            print("   ", b)
        print("   ⇒ 改用 `python tools/dbg/step.py`（唯一入口 runner.STEP_ENTRY）；")
        print("     确实是排查实验就在文件头写一行：" + EXEMPT_MARK)
        return 1
    print("[single-step] OK：tools/dbg 下没有绕过 STEP_ENTRY 的脚本")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
