# -*- coding: utf-8 -*-
"""按门宽分级前进（作者 2026-12-13 裁决 A）。

实测 22:11 休整区(12/13)：固定 0.5s/步时门宽 210→294px 用了 6 步、每步 20 秒
⇒ 进一个区要 5 分钟。门宽是可靠距离信号 ⇒ 远走大步、近走小步。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
SRC = _HERE.parent / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(_HERE.parent / "src"))


def _block() -> str:
    text = SRC.read_text(encoding="utf-8")
    i = text.index("if abs(_err_d) <= _dead_d:")
    return text[i:i + 1200]


def test_step_is_graded_by_width():
    b = _block()
    assert "_step_s = 1.0 if _w_d < 300 else (0.7 if _w_d < 500 else 0.5)" in b, \
        "步长必须按门宽分级"


def test_far_door_uses_big_step():
    b = _block()
    assert "_w_d < 300" in b and "1.0" in b


def test_near_door_keeps_small_step():
    b = _block()
    assert "_w_d < 500 else 0.5" in b, "近门必须回落到 0.5s，防冲过头"


def test_uses_single_key_channel():
    b = _block()
    assert '_send_key_raw("w", up=False)' in b and '_send_key_raw("w", up=True)' in b
