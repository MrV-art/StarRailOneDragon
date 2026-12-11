# -*- coding: utf-8 -*-
"""单步入口唯一（作者 2026-12-11）：单步调试必须走 runner.STEP_ENTRY。"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_step_entry_exists_and_is_the_raw_step():
    R = _runner()
    assert hasattr(R, "STEP_ENTRY"), "runner 缺 STEP_ENTRY（单步唯一入口）"
    assert R.STEP_ENTRY is R._flow_step_once_raw


def test_step_entry_is_callable_and_documented():
    R = _runner()
    assert callable(R.STEP_ENTRY)
    doc = (R._flow_step_once_raw.__doc__ or "")
    assert "单步" in doc


def test_step_tool_uses_step_entry_only():
    src = (_ROOT / "tools" / "dbg" / "step.py").read_text(encoding="utf-8")
    assert "STEP_ENTRY" in src
    # step.py 文档里会提到这些名字（讲清为什么不许绕），但只要**可执行代码**里没有调用即可
    for line in src.splitlines():
        code = line.split("#", 1)[0]
        for banned in ("_advance_stage_loop", "_battle_step"):
            assert banned not in code or "`" in code, f"step.py 里出现了直接调用：{line.strip()}"


def test_precommit_has_single_step_gate():
    cfg = (_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "id: single-step" in cfg
    assert "single_step_gate.py" in cfg
