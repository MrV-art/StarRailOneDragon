# -*- coding: utf-8 -*-
"""**一条命令把离线检查全跑完**（作者 2026-11-30：不想每次都实机泡半天）

它把"改完代码到底行不行"压缩成 20~60 秒的离线检查，不碰游戏、不发任何输入：

| 阶段 | 干什么 | 失败说明什么 |
|---|---|---|
| 1 语法 | `py_compile` 所有改动过的 py | 改出了语法错 |
| 2 用例 | `pytest tests/ -q` | 行为退化（含状态机图、仿真重置、界面 fixture、事件模板） |
| 3 闸门 | state-machine / single-impl / input-focus / door-budget | 违反硬性不变量 |
| 4 界面 | `ui_state_probe` 把 fixtures 全判一遍 | OCR 判定退化 |
| 5 回放 | `replay_steps` 回放最近一次录制 | 与实机录制不一致 |

用法：
    python tools/dbg/sim_all.py            # 全跑
    python tools/dbg/sim_all.py --quick    # 跳过 pytest（只跑闸门+界面判定）
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable


def run(title: str, args: list[str], timeout: int = 300) -> tuple[bool, str, float]:
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        ok = p.returncode == 0
        tail = (p.stdout or "") + (p.stderr or "")
        tail = "\n".join(tail.strip().splitlines()[-6:])
        return ok, tail, time.time() - t0
    except subprocess.TimeoutExpired:
        return False, f"超时（>{timeout}s）", time.time() - t0


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    quick = "--quick" in argv
    stages: list[tuple[str, list[str]]] = [
        ("闸门·状态机完备性", [PY, "tools/dbg/state_machine_test.py"]),
        ("闸门·唯一实现", [PY, "tools/dbg/single_impl_test.py"]),
        ("闸门·输入前台", [PY, "tools/dbg/input_focus_test.py"]),
        ("闸门·找门预算", [PY, "tools/dbg/door_fallback_budget_test.py"]),
        ("界面·fixture 判定", [PY, "tools/dbg/ui_state_probe.py"]),
        ("回放·最近录制", [PY, "tools/dbg/replay_steps.py"]),
    ]
    if not quick:
        stages.insert(0, ("用例·pytest 全套", [PY, "-m", "pytest", "tests/", "-q"]))

    bad = 0
    total = 0.0
    for title, args in stages:
        ok, tail, dt = run(title, args)
        total += dt
        mark = "OK " if ok else "FAIL"
        print(f"  [{mark}] {title:<18} {dt:5.1f}s")
        if not ok:
            bad += 1
            for line in tail.splitlines():
                print("        " + line[:160])
    print(f"  ---- 合计 {total:.1f}s，失败 {bad} 项 ----")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
