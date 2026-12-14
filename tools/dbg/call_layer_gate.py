# -*- coding: utf-8 -*-
"""闸门 ㉝：**判据调用图无环 + 分层**（2026-12-15 失效分析 F1）。

事故（2026-12-14 23:0x，接入 `adventure_exit` 时）：
    `_screen_kind` → `_unsupported_area_exit_needed` → `_in_battle_now`
    → `ui_flow.detect_state` →（又）`_screen_kind` ⇒ **无限递归**；
    pytest 卡死 431 秒（真机上就是"卡死"）。没有任何闸门能抓。

规则（两条）：
  R1 **无环**：判定入口之间不许形成调用环（DFS 找环，打印完整环路径）。
  R2 **分层**：带 `rows` 参数的"判据函数"（只吃已算好的 OCR 行）**不许**调用
     状态判定层的三个入口：`detect_state` / `_screen_kind` / `is_in_run`。
      （判据要从"看屏幕"里彻底独立出来，否则就会像这次一样绕回去。）

用法：
    python tools/dbg/call_layer_gate.py
    python tools/dbg/call_layer_gate.py --selftest
"""
from __future__ import annotations

import argparse
import ast
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILES = (
    ("runner", os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "runner.py")),
    ("ui_flow", os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "ui_flow.py")),
)
#: 状态判定层入口（L2）。判定入口之间不许成环。
ENTRY_POINTS = ("_screen_kind", "detect_state", "_unsupported_area_exit_needed", "_in_battle_now")
#: 判据（L1，吃 rows）不许调的 L2
FORBIDDEN_FROM_PREDICATE = ("detect_state", "_screen_kind", "is_in_run")


def _collect():
    """返回 func_name -> (file_tag, lineno, set(called_names), has_rows_param)。"""
    out = {}
    for tag, path in FILES:
        if not os.path.isfile(path):
            continue
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            calls = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    if nm:
                        calls.add(nm)
            args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
            out[node.name] = (tag, node.lineno, calls, ("rows" in args))
    return out


def _cycles(graph, start):
    """DFS 找从 start 出发能回到自己的环，返回若干环路径。"""
    found = []

    def dfs(node, path, seen):
        for nxt in graph.get(node, ()):
            if nxt == start:
                found.append(path + [nxt])
                continue
            if nxt in seen or nxt not in graph:
                continue
            dfs(nxt, path + [nxt], seen | {nxt})

    dfs(start, [start], {start})
    return found[:3]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        g = {"A": {"B"}, "B": {"A"}, "C": {"A"}}
        cyc = _cycles(g, "A")
        print("自测：环 =", cyc)
        return 0 if cyc and cyc[0][0] == "A" and cyc[0][-1] == "A" else 1

    info = _collect()
    graph = {k: v[2] for k, v in info.items()}
    bad = []

    print("R1 判定入口无调用环：")
    for name in ENTRY_POINTS:
        if name not in graph:
            print("   · %s 不存在（跳过）" % name)
            continue
        cyc = _cycles(graph, name)
        if cyc:
            for c in cyc:
                print("   ✗ 环：%s" % " → ".join(c))
                bad.append("调用环：" + " → ".join(c))
        else:
            print("   ✓ %s 无环" % name)

    print("R2 判据（带 rows 参数）不许调 L2 入口：")
    n_pred = 0
    for name, (tag, line, calls, has_rows) in sorted(info.items()):
        if not has_rows:
            continue
        n_pred += 1
        hit = [c for c in FORBIDDEN_FROM_PREDICATE if c in calls]
        if hit:
            print("   ✗ %s（%s:%d，吃 rows）调了 %s" % (name, tag, line, hit))
            bad.append("%s（吃 rows）调了 %s" % (name, hit))
    print("   （检查了 %d 个带 rows 参数的判据）" % n_pred)

    if bad:
        print("❌ 闸门 ㉝：%d 项不合格" % len(bad))
        for b in bad:
            print("   · " + b)
        return 1
    print("✅ 闸门 ㉝：判据调用图无环、分层干净")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
