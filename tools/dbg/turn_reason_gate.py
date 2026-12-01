# -*- coding: utf-8 -*-
"""静态闸门 #18：`_turn_ctx` / `move_allowed` 的**场景名必须存在于策略表**。

由来（2026-12-01 实机事故）：
    flow 的门分支写了 `_turn_ctx("door_approach", ...)`，而 `door_approach`
    **从没登记在 `TURN_POLICY`** ⇒ 运行时 `turn_allowed()` 返回 False ⇒
    每次"决定转向"都静默被拒，4 轮 flow 一次都没真的转，日志却显示"自适应转向 dx=…"。

作者质疑（对）：「这个闸门不是应该代码审查时生效吗，怎么执行时才生效」——
    · 裸调 `_turn_camera` 早有静态检查（stage_order_test.py:74）
    · 但 **reason 名字是否存在** 只查运行时 ⇒ 拼错名 = 静默不动，最难发现的一种

本闸门用 AST 扫源码里的**字面量**（不执行、不导入）：

    1. `_turn_ctx("X", ...)` / `_turn_guarded("X", ...)` ⇒ X 必须 ∈ TURN_POLICY
    2. `move_allowed("X")` / `_walk_ctx("X", ...)`    ⇒ X 必须 ∈ MOVE_POLICY

变量（非字面量）跳过；策略表用 AST 解析常数，不 import 运行时代码。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
POLICY = SRC / "sr_od" / "app" / "div_uni" / "m7a_port" / "move_policy.py"

#: 这些函数的第一参数是"场景名"，必须在对应表里登记
TURN_FUNCS = {"_turn_ctx", "_turn_guarded", "turn_allowed"}
MOVE_FUNCS = {"move_allowed", "_walk_ctx", "walk_allowed"}


def _dict_keys(path: Path, var: str) -> set[str]:
    """用 AST 读模块级 `var = {...}` 的字符串键（不 import 运行时代码）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == var:
                    keys = set()
                    for k in node.value.keys:
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            keys.add(k.value)
                    return keys
        if isinstance(node, ast.AnnAssign) and isinstance(node.value, ast.Dict):
            if isinstance(node.target, ast.Name) and node.target.id == var:
                return {k.value for k in node.value.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return set()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not POLICY.is_file():
        print(f"  X 找不到策略表 {POLICY}")
        return 1
    turn_keys = _dict_keys(POLICY, "TURN_POLICY")
    move_keys = _dict_keys(POLICY, "MOVE_POLICY")
    if not turn_keys:
        print("  X 策略表 TURN_POLICY 解析为空（闸门自己坏了）")
        return 1
    print(f"  策略表：TURN_POLICY {len(turn_keys)} 项 / MOVE_POLICY {len(move_keys)} 项")

    bad: list[str] = []
    checked = 0
    for f in SRC.rglob("*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in (TURN_FUNCS | MOVE_FUNCS):
                continue
            if not node.args:
                continue
            arg0 = node.args[0]
            if not (isinstance(arg0, ast.Constant) and isinstance(arg0.value, str)):
                continue          # 变量/表达式：静态无法判定，跳过
            checked += 1
            key = arg0.value
            pool, label = (turn_keys, "TURN_POLICY") if name in TURN_FUNCS else (move_keys, "MOVE_POLICY")
            if key not in pool:
                bad.append(f"{f.relative_to(ROOT)}:{node.lineno} {name}(\"{key}\") "
                           f"⇒ 未登记在 {label}")

    print(f"  检查了 {checked} 处场景名字面量")
    if bad:
        print(f"  X 有 {len(bad)} 处场景名不存在于策略表（运行时会被静默拒绝）：")
        for b in bad:
            print(f"    · {b}")
        print(f"  合法 TURN_POLICY：{sorted(turn_keys)}")
        print("  结果：FAIL")
        return 1
    print("  ✓ 所有场景名都已登记")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
