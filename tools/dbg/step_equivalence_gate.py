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

#: ★ 2026-12-14（FMEA M2）：`_our_loop` 在调 `flow_step_once` **之前**允许调用的决策分支。
#:   有理由留在循环里的（多数是"面板/事件分页这类 flow_step_once 不认的兜底"），
#:   新增一个就必须在这里登记 —— 否则说明"连续跑又长出了一套自己的决策"。
PRE_LOOP_ALLOW = {
    "_handle_event_ui",        # 事件对话面板（flow 的第一步）
    "_handle_station_select",  # 选站点卡（唯一实现：读卡名 + 优先级 + 后置断言）
    "_is_station_select",      # 判据（只读）
    "_is_event_page",          # 判据（只读）
    "_dismiss_panel_verified", # 关通用面板（可点空白处关闭）
}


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

    # ---- L2.5 前置分支白名单（2026-12-14 FMEA M2）----
    #   事故：`_our_loop` 在调 `flow_step_once` **之前**自己挂了一套「站点选择」分支，
    #   用的是盲点版 `_pick_station`（按硬编码坐标连点三张卡）⇒ 2/13 被选进「冒险」。
    #   原来的 L2 只查"有没有调用"，不查"调用之前还有没有另一套决策" ⇒ 漏。
    #   现在：`_our_loop` 里调用的 `_handle_*/_pick_*/_choose_*` 必须在白名单里，
    #   新增即红（要加就登记 + 写清为什么不能走 flow_step_once）。
    if loop is not None:
        print("  L2.5 连续跑前置分支白名单：")
        found: dict[str, list[int]] = {}
        for n in ast.walk(loop):
            if isinstance(n, ast.Call):
                nm = getattr(n.func, "id", None) or ""
                if nm.startswith(("_handle_", "_pick_", "_choose_")):
                    found.setdefault(nm, []).append(n.lineno)
        extra = sorted(k for k in found if k not in PRE_LOOP_ALLOW)
        for k in sorted(found):
            flag = "✓" if k in PRE_LOOP_ALLOW else "✗"
            print(f"   {flag} {k} 行 {sorted(found[k])}")
        if extra:
            bad.append("连续跑在 flow_step_once 之前调了白名单外的决策分支：%s "
                       "（要么删掉、要么登记进 PRE_LOOP_ALLOW 并说明理由）" % ", ".join(extra))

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
