# -*- coding: utf-8 -*-
"""单步调试的「界面」显示必须与判据一致（2026-12-15 待办 5）。

事故：`[单步] 界面=in_run` 而 `[单步] 结论=界面=choice_page ⇒ …` 对不上 ——
`界面=` 用的是 `ui_flow.detect_state()`，结论用 `_screen_kind()`（动作真正按它分发）。
现在两个都打：`界面=<_screen_kind>（ui_flow=<detect_state>）`。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEP = ROOT / "tools" / "dbg" / "step.py"


def test_step_prints_screen_kind_and_ui_state():
    src = STEP.read_text(encoding="utf-8")
    assert "（ui_flow=" in src, "要同时打 _screen_kind 与 detect_state"
    assert "kind_before = R._screen_kind()" in src
    assert "kind_after = R._screen_kind()" in src
    assert "界面={kind_before}" in src and "界面={kind_after}" in src, \
        "「界面=」必须跟「结论」用同一个判据（_screen_kind）"
