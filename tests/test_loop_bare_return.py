# -*- coding: utf-8 -*-
"""闸门 ㊲ + 事件页 gate 回归（2026-12-15 失效分析：_our_loop 的裸 return）。
（注：那条 ①.7 gate 已在 G4-1 删除，交给 flow 的 event_panel 分支；裸 return 口径由下面的 AST 断言守。）

事故：`runner._our_loop` 的「①.7 事件页」分支结尾是裸 `return`
（来自 `d3856717` 把 3 处 `continue` 批量改成 `return`）⇒ 返回 None
⇒ 连续跑 11 分钟后静默结束 `[连续] 结束 ok=None`。
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
GATE = ROOT / "tools" / "dbg" / "loop_bare_return_gate.py"


def test_no_bare_return_in_bool_function_loop():
    """闸门 ㊲ 的口径：bool 函数 + 循环体 + 裸 return ⇒ 一处都不许有。"""
    tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
    bad = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        ann = ast.unparse(fn.returns) if fn.returns is not None else ""
        if ann != "bool":
            continue
        for loop in ast.walk(fn):
            if isinstance(loop, (ast.While, ast.For)):
                for sub in ast.walk(loop):
                    if isinstance(sub, ast.Return) and sub.value is None:
                        bad.append((fn.name, sub.lineno))
    assert not bad, f"bool 函数循环体里有裸 return：{bad}"


def test_run_continuous_warns_on_none():
    """`ok is None` 必须被明确告警（不再只打 `ok=None` 就按失败退出）。"""
    src = (ROOT / "tools" / "dbg" / "run_continuous.py").read_text(encoding="utf-8")
    assert "ok is None" in src
    assert "主循环返回 None" in src


def test_gate_selftest_passes():
    r = subprocess.run([sys.executable, str(GATE), "--selftest"], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    r2 = subprocess.run([sys.executable, str(GATE)], cwd=str(ROOT),
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r2.returncode == 0, r2.stdout + r2.stderr
