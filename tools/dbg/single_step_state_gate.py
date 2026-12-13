#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""闸门 ㉗「单步可重入」：决策用的跨轮状态必须落盘。

事故（2026-12-13，一天内三次同类）：
  1. `_SEARCH_COUNT`（小步搜索计数）→ 单步永远停在 1/4，永远不报 BLOCKED
  2. 居中 `prev_err/scale`（振荡保护）→ 单步每步都当"第一次"，门前来回甩 2 倍过冲
  3. `_BLIND_WALK_COUNT`（盲走找 F 计数）→ 20:38 与 20:41 都报「盲走第 1/12 步」

根因同一个：**单步调试每步是新进程**，模块级 dict/list 计数器归零 ⇒ 单步与连续跑不等价。

规则：runner.py 里以 `_COUNT` / `_COUNTS` / `_STATE` 结尾的模块级可变状态，
必须同时出现对应的 `_load_*` 与 `_save_*`（读写 `runtime_state.json`），否则红。
允许白名单（确实不需要跨进程的，例如纯缓存）：
  · `_SEARCH_COUNT` 已改为 `_load_probe_budget` 读写（登记在下方 ALLOW）
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

#: 允许不落盘的名字（纯内存缓存，不参与跨轮决策）
ALLOW = {
    "_EYE_TPL_CACHE",       # 模板缓存：每次进程重建无副作用
    "_CENTER_STATE_LOADED",  # 一次性加载标志
}

#: 每个可变状态 → 必须出现的落盘函数名（load, save）
NEED = {
    "_SEARCH_COUNT": ("_load_probe_budget", "_save_probe_budget"),
    "_CENTER_STATE": ("_load_overshoot", "_save_overshoot"),
    "_BLIND_WALK_COUNT": ("_load_blind_walk", "_save_blind_walk"),
    "_ENGAGE_NO_TARGET_AREAS": ("_load_no_target_areas", "_save_no_target_areas"),
    "_ENGAGE_TRIED_AREAS": ("_load_engage_tried", "_save_engage_tried"),
}

#: 模块级可变状态声明（dict/list/set 字面量）
DECL = re.compile(r"^([A-Z_][A-Z0-9_]*)\s*(?::\s*[^=]+)?=\s*(\{\}|\[\]|set\(\)|\{\s*$)", re.M)


def check() -> list[str]:
    text = RUNNER.read_text(encoding="utf-8")
    problems: list[str] = []
    names = {m.group(1) for m in DECL.finditer(text)}
    for name in sorted(names):
        if name in ALLOW:
            continue
        if not (name.endswith("COUNT") or name.endswith("COUNTS")
                or name.endswith("STATE") or name.endswith("AREAS")):
            continue
        need = NEED.get(name)
        if need is None:
            problems.append(
                f"{name}: 决策用的模块级可变状态，但没有在 NEED 里登记落盘函数"
                f"（单步每步新进程 ⇒ 会归零）")
            continue
        for fn in need:
            if f"def {fn}(" not in text:
                problems.append(f"{name}: 缺落盘函数 {fn}()")
            elif f"{fn}(" not in text.replace(f"def {fn}(", "", 1):
                problems.append(f"{name}: 落盘函数 {fn}() 定义了但没被调用")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("❌ 单步可重入（㉗）未通过：")
        for p in problems:
            print("   " + p)
        print("\n修法：把该状态读写进 debug/runtime_state.json（参考 _load_blind_walk / _save_blind_walk），")
        print("      并在本闸门 NEED 里登记；确实不需要跨进程的，加进 ALLOW 并写理由。")
        return 1
    print("✅ 单步可重入（㉗）：决策状态都已落盘")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
