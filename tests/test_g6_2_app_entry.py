# -*- coding: utf-8 -*-
"""G6-2（2026-12-16）：一条龙 `div_uni` 入口切到新外层循环 `runner._our_loop`。

以前 `DivUniApp._worker` 调旧 `div_uni_auto.run(max_areas=...)`（7000 行旧模块的外层循环）。
现在：bridge.install_bridge(ctx.controller) → entry.install_entry_hook() →
runner.ensure_ready(enter_run=not skip_entry) → runner._our_loop(du)（与单步/连续跑同一决策链）。

用 AST 判定（注释/docstring 里提到旧名字不算"还在用"）。
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "sr_od" / "application" / "div_uni" / "div_uni_app.py"


def _tree():
    return ast.parse(APP.read_text(encoding="utf-8"))


def _worker_fn(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == "_worker":
            return n
    raise AssertionError("找不到 _worker")


def _calls(fn):
    out = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            out.append(getattr(f, "attr", None) or getattr(f, "id", None) or "")
    return out


def test_worker_uses_new_loop():
    fn = _worker_fn(_tree())
    calls = _calls(fn)
    for need in ("_our_loop", "ensure_ready", "install_bridge", "install_entry_hook",
                 "uninstall_bridge", "MethodType"):
        assert need in calls, "_worker 缺调用 %s" % need
    assert "run" not in calls, "_worker 还在调 .run()（旧 div_uni_auto.run）"
    src = ast.get_source_segment(APP.read_text(encoding="utf-8"), fn) or ""
    assert "enter_run=not self.config.skip_entry" in src, "skip_entry 配置要生效"
    assert "release_all_keys" in src, "收尾必须释放按键"
    assert "max_minutes=" in src, "_our_loop 要传时间预算"


def test_app_module_no_legacy_import():
    tree = _tree()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            assert "div_uni_auto" not in n.module, "还在 import div_uni_auto"
        if isinstance(n, ast.Import):
            for a in n.names:
                assert "div_uni_auto" not in a.name, "还在 import div_uni_auto"


def test_our_loop_is_the_one_used_by_run_continuous_too():
    """㉑ 的口径：单步/连续/一条龙 app 都走同一个决策链。"""
    rc = (ROOT / "tools" / "dbg" / "run_continuous.py").read_text(encoding="utf-8")
    assert "runner._our_loop(" in rc, "run_continuous 也调 _our_loop"
    src = APP.read_text(encoding="utf-8")
    assert "runner._our_loop(" in src, "一条龙 app 调 _our_loop"
