# -*- coding: utf-8 -*-
"""静态闸门 #19：**决策分支不许在同一函数里重复**（防"修一处漏一处"）。

由来（2026-12-01 实机两次白跑）：
    `flow` 里出现了**两份**标题牌兜底、**两份** `station_select` 分支：
      · 我给第一份加闸门，第二份没加 ⇒ 首领区阶段行读空那一刻，
        第二份抢在战斗分支前面走了一步 W，连跑两轮都没开怪。
      · 重复的 station 分支更隐蔽：走的是同一个函数，只是**第二个永远执行不到**，
        但一旦有人改第一个、不 care 第二个，就会产生"看起来改了其实没生效"。

判据（AST，按**外层函数**分组统计）：
    L1 **同一函数里同一被测函数被调用 > 1 次** ⇒ FAIL
        （这就是"两份分支"的机械特征）
    L2 全局调用总数超过 TOTAL_CAP ⇒ FAIL（防止在多个函数里各写一份）

`TOTAL_CAP` 是"确实有多个正当调用方"的白名单，写在这里并附理由；
**新增一项必须写清楚为什么需要多个调用方**。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

#: 被测函数 → 允许的**全局**调用点数（键必须给出"为什么允许多个"的理由）
#: 值 = (全局上限, 单函数内上限 or None, 理由)
#:   · 单函数内上限 None ⇒ 不检查「同一函数里多次调用」（工具类函数本就多处调用）
#:   · 决策分支类函数必须给 1：同一函数里出现两次就是多份分支，实测害过我们
TOTAL_CAP = {
    "_pick_title_plate": (1, 1, "标题牌兜底只许一处（实测重复过两份）"),
    "_handle_event_ui": (2, 1, "事件页收尾：_our_loop 与 flow 各一处，都是正当调用方"),
    "_handle_choice_page": (2, 1, "_handle_event_ui 内转发 + flow 各一处，正当"),
    "_handle_station_select": (1, 1, "选站只许 flow 一处"),
    "_battle_step": (1, 1, "开怪单步只许 flow 一处"),
    "_wiggle_reacquire": (1, 1, "抖动重捕只许一处"),
    "_door_state_stable": (1, 1, "门状态滞回只许一处"),
    "_dx_for_want": (99, None, "dx 唯一算法（工具函数），不同分支各自算 dx 是正常的"),
}


def _enclosing_map(tree: ast.AST) -> dict[int, str]:
    """行号 → 最内层函数名（用函数体行区间建表）。"""
    spans: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append((node.lineno, max(
                getattr(n, "end_lineno", node.lineno) or node.lineno for n in ast.walk(node)),
                node.name))
    out = {}
    for lo, hi, name in spans:
        for ln in range(lo, hi + 1):
            out.setdefault(ln, name)
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not TARGET.is_file():
        print(f"  X 找不到 {TARGET}")
        return 1
    tree = ast.parse(TARGET.read_text(encoding="utf-8", errors="replace"))
    encl = _enclosing_map(tree)

    sites: dict[str, list[tuple[str, int]]] = {k: [] for k in TOTAL_CAP}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "id", None) or getattr(fn, "attr", None)
        if name in sites:
            sites[name].append((encl.get(node.lineno, "<module>"), node.lineno))

    bad: list[str] = []
    print("  关键函数调用点（按外层函数分组）：")
    for name, (cap, per_fn, why) in TOTAL_CAP.items():
        hits = sorted(sites.get(name, []), key=lambda t: t[1])
        by_fn: dict[str, list[int]] = {}
        for outer, ln in hits:
            by_fn.setdefault(outer, []).append(ln)
        dup = ({k: v for k, v in by_fn.items() if len(v) > 1}
               if per_fn is not None else {})
        over = len(hits) > cap
        flag = "✗" if (dup or over) else "✓"
        print(f"   {flag} {name:24s} 共 {len(hits)} 处 / 上限 {cap} —— {why}")
        for outer, lines in by_fn.items():
            mark = "  ← 同一函数里重复！" if len(lines) > 1 else ""
            print(f"       {outer}: 行 {lines}{mark}")
        if dup:
            bad.append(f"{name} 在 {list(dup)} 里各重复（同一函数多份分支）")
        elif over:
            bad.append(f"{name} 全局 {len(hits)} 处 > 上限 {cap}")

    if bad:
        print(f"  X {len(bad)} 项不合格：")
        for b in bad:
            print(f"    · {b}")
        print("  结果：FAIL —— 合并成一处（带齐闸门）后再改 TOTAL_CAP")
        return 1
    print("  ✓ 决策分支无重复实现")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
