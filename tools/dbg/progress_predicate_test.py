# -*- coding: utf-8 -*-
"""L5：**过区判据结构检查** —— 阶段键必须是"归一化后"的键。

由来（2026-11-29 20:2x，r96 假过区）：
  代码里有 20+ 处
      key0 = _stage_key()
      if k != key0:            # ⇒ 判定"已过区"
  而 `_stage_key()` 原来返回**完整元组**（含位面字原文）。OCR 把「第二位面」读成
  「第工位面/第丁位面」时，同一状态的 key 就变了 ⇒ r96 直线走 12 秒画面毫无变化，
  却报"已过区"，然后空转到 125 秒 LOOP_ERROR。

  ⇒ 治本不是去改那 20 处调用，而是让 **`_stage_key()` 本身只返回归一化键**
    （位面字固定为 "?"，区域名必须命中 STATION_KEYWORDS 才算有效读）。

本闸门做两件事：
  R1（硬）`_parse_stage` 的 `return` 里，第 3 个元素必须是字面量 "?" ——
     防止有人再把它改回 `plane`（那就会重新引入 OCR 抖动）。
  R2（提示）统计代码里 `_stage_key()` 结果的 `!=` 比较次数，打印出来便于审阅。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def main() -> int:
    tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
    parse_stage = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_parse_stage":
            parse_stage = node
            break
    if parse_stage is None:
        print("  X 找不到 _parse_stage，无法验证归一化")
        return 1

    ok = False
    raw_plane: list[str] = []
    for node in ast.walk(parse_stage):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            elts = node.value.elts
            if len(elts) >= 3:
                third = elts[2]
                if isinstance(third, ast.Constant) and third.value == "?":
                    ok = True
                elif isinstance(third, ast.Name):
                    raw_plane.append(f"第 {node.lineno} 行返回 {third.id}")
    if not ok:
        for p in raw_plane:
            print(f"  X {p}（位面字未被归一化）")
        print("  结果：FAIL —— _parse_stage 必须返回位面 \"?\"，否则阶段键会随 OCR 抖动"
              "（r96 假过区根因）")
        return 1

    # R2：把仍在用完整键做 != 比较的地方统计出来（信息，不拦）
    holders_by_func: dict[str, set[str]] = {}
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef):
            continue
        holders = set()
        for node in ast.walk(func):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) \
                    and isinstance(node.value.func, ast.Name) and node.value.func.id == "_stage_key":
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        holders.add(t.id)
        if holders:
            holders_by_func[func.name] = holders
    cmp_count = 0
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef):
            continue
        holders = holders_by_func.get(func.name, set())
        for node in ast.walk(func):
            if isinstance(node, ast.Compare):
                names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
                if len(names & holders) >= 2 or (
                        (names & holders) and isinstance(node.left, ast.Call)
                        and getattr(node.left.func, "id", "") == "_stage_key"):
                    cmp_count += 1
    print(f"  OK _parse_stage 已归一化位面字（\"?\"）")
    print(f"  ! 仍用阶段键做 !=/== 比较的地方：{cmp_count} 处（已由归一化保护，仅供审阅）")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
