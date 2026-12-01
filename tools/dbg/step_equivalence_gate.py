# -*- coding: utf-8 -*-
"""静态闸门 ㉑：**连续跑必须复用单步决策链**（单步↔连续等价性的 L1+L2）。

作者的问题（2026-12-01）：
    「如何证明我们单步调试产出的结果，在正式连续跑的时候依然可用呢」

工程结论：**唯一实现**是前提 —— 单步与连续必须调同一个 step 函数，
否则单步调出来的东西对连续跑没有任何约束力。

本闸门做两件事（纯静态、毫秒级）：
    L1 **能力存在**：仓库里必须有
        · `flow_step_once`（单步入口，唯一决策表）
        · `_flow_step_once_raw`（决策实现）
        · `tools/dbg/plan_step.py`（预演，前置声明"下一步做什么"）
        · `tools/dbg/replay_evidence.py`（确定性回放）
    L2 **连续跑复用**：`_our_loop`（自研主循环）的 AST 里必须出现 `flow_step_once` 调用。
        没有它 ⇒ 连续跑走的是另一套处理器 ⇒ 单步验证失效，判 FAIL。

不在本闸门内（留给 L3 动态）：
    · 回放一致率 ≥ 基线（需要存证帧 + 快照，见 docs/待办.md）
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

#: 必须具备的单步调试能力（路径相对仓库根）
REQUIRED_FILES = (
    ROOT / "tools" / "dbg" / "plan_step.py",
    ROOT / "tools" / "dbg" / "replay_evidence.py",
    ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "evidence.py",
)
#: 必须存在的单步入口函数
REQUIRED_FUNCS = ("flow_step_once", "_flow_step_once_raw")
#: 必须复用单步决策链的连续跑入口
CONTINUOUS_FN = "_our_loop"
#: 连续跑入口里必须出现的调用
MUST_CALL = "flow_step_once"


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                              # noqa: BLE001
            pass

    bad: list[str] = []

    # ---- L1 能力存在 ----
    print("  L1 单步调试能力：")
    for p in REQUIRED_FILES:
        exist = p.is_file()
        print(f"   {'✓' if exist else '✗'} {p.relative_to(ROOT)}")
        if not exist:
            bad.append(f"缺少 {p.relative_to(ROOT)}")

    if not RUNNER.is_file():
        print(f"  ✗ 找不到 {RUNNER}")
        return 1
    tree = ast.parse(RUNNER.read_text(encoding="utf-8", errors="replace"))
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for name in REQUIRED_FUNCS:
        ok = name in funcs
        print(f"   {'✓' if ok else '✗'} runner.{name}()")
        if not ok:
            bad.append(f"runner 里缺少 {name}()")

    # ---- L2 连续跑复用单步 ----
    print("  L2 连续跑复用单步决策链：")
    loop = funcs.get(CONTINUOUS_FN)
    if loop is None:
        print(f"   ✗ runner 里找不到 {CONTINUOUS_FN}()")
        bad.append(f"runner 里缺少 {CONTINUOUS_FN}()")
    else:
        hits = []
        for n in ast.walk(loop):
            if isinstance(n, ast.Call):
                nm = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
                if nm == MUST_CALL:
                    hits.append(n.lineno)
        print(f"   {'✓' if hits else '✗'} {CONTINUOUS_FN}() 调用 {MUST_CALL}(): 行 {sorted(hits)}")
        if not hits:
            bad.append(f"{CONTINUOUS_FN}() 没有调用 {MUST_CALL}()（连续跑另有一套实现）")

    if bad:
        print(f"  X {len(bad)} 项不合格：")
        for b in bad:
            print(f"    · {b}")
        print("  结果：FAIL —— 单步与连续必须是同一个决策链")
        return 1
    print("  ✓ 单步能力齐备，且连续跑复用同一个决策链")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
