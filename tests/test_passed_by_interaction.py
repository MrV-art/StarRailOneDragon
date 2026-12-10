# -*- coding: utf-8 -*-
"""过区成功判据②回归：按 F 交互成功 + 界面变化 ⇒ 判过区（作者 2026-12-10 指出）。

2026-12-10 21:11 实机反例（修前）：
    门居中 -56px → 接近 门宽 640→815 → 按 F（`视为已触发交互`，返回 True）
    → 循环丢了返回值 → 界面已是「选择下一站」→ 10 次「走不动」→ 150s 耗尽 → ok=False
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _p(f_ok, key, ui, battle):
    from sr_od.app.div_uni.m7a_port import runner as R

    return R._passed_by_interaction(f_ok, key, ui, battle)


def test_f_ok_with_handoff_ui_is_passed():
    """实机那一刻：F 成功、界面已变成 station ⇒ 必须判过区。"""
    assert _p(True, None, "station", False) is True
    assert _p(True, None, "choice", False) is True
    assert _p(True, None, "popup_close", False) is True
    assert _p(True, None, "du_home", False) is True
    assert _p(True, None, "pause", False) is True


def test_f_ok_with_stage_line_gone_is_passed():
    """阶段行消失（过场/加载）也算过区。"""
    assert _p(True, None, "unknown", False) is True


def test_f_ok_but_nothing_changed_is_not_passed():
    """按了 F 但界面没变、阶段行还在 ⇒ 不许报成功（防假成功）。"""
    assert _p(True, ("6", "13"), "in_run", False) is False


def test_f_failed_is_never_passed():
    assert _p(False, None, "station", False) is False
    assert _p(False, None, "unknown", False) is False


def test_in_battle_never_passed():
    """战斗中阶段行本来就会消失 ⇒ 不许当成过区。"""
    assert _p(True, None, "unknown", True) is False
    assert _p(True, None, "station", True) is False


def test_handoff_states_are_defined():
    from sr_od.app.div_uni.m7a_port import runner as R

    assert "station" in R.HANDOFF_UI_STATES
    assert "choice" in R.HANDOFF_UI_STATES


def test_advance_loop_uses_press_f_result():
    """结构闸门：循环里不许再写成 `_press_f_series(k0)` 而丢掉返回值。"""
    src = (Path(_ROOT) / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    assert "_press_f_series(k0)" in src
    assert "f_ok = _press_f_series(k0)" in src, "循环里必须接住按 F 的返回值"
    assert "_passed_by_interaction(f_ok" in src, "必须用「F 成功 + 界面变化」判过区"
