# -*- coding: utf-8 -*-
"""2026-12-31（作者「改」）：HUD 文字读不到时，用「自动战斗/二倍速」开关图标当进战第二判据。

实机 01:19~01:34 连续 4 次「连续 8 次未进战」：阶段行 OCR 残串（'3/3'/'1/1'/'1/4'）⇒ HUD 词读不到，
但日志里 自动战斗=on(1.00)（开关图标在 ⇒ 其实已进战）。现在 `_in_battle_now` 在 HUD 词没读到时
再问 `_battle_toggles_visible()`（battle_ui 的 on/off/slashed 都算可见）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


def _BU():
    from sr_od.app.div_uni.m7a_port import battle_ui
    return battle_ui


def test_toggles_visible_helper():
    R = _R()
    BU = _BU()
    old_a, old_s = BU.auto_battle_state, BU.speed_state
    try:
        BU.auto_battle_state = lambda frame=None: ("on", 1.0)
        BU.speed_state = lambda frame=None: ("unknown", 0.5)
        assert R._battle_toggles_visible() is True
        BU.auto_battle_state = lambda frame=None: ("unknown", 0.4)
        BU.speed_state = lambda frame=None: ("slashed", 0.9)
        assert R._battle_toggles_visible() is True
        BU.auto_battle_state = lambda frame=None: ("unknown", 0.4)
        BU.speed_state = lambda frame=None: ("unknown", 0.5)
        assert R._battle_toggles_visible() is False
    finally:
        BU.auto_battle_state, BU.speed_state = old_a, old_s


def test_in_battle_now_falls_back_to_toggles(monkeypatch):
    R = _R()
    BU = _BU()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: [])
    monkeypatch.setattr(R, "_BATTLE_VETO_BY_UI", False)
    monkeypatch.setattr(BU, "auto_battle_state", lambda frame=None: ("on", 1.0))
    monkeypatch.setattr(BU, "speed_state", lambda frame=None: ("unknown", 0.5))
    assert R._in_battle_now_uncached() is True


def test_in_battle_now_false_when_nothing(monkeypatch):
    R = _R()
    BU = _BU()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: [])
    monkeypatch.setattr(R, "_BATTLE_VETO_BY_UI", False)
    monkeypatch.setattr(BU, "auto_battle_state", lambda frame=None: ("unknown", 0.4))
    monkeypatch.setattr(BU, "speed_state", lambda frame=None: ("unknown", 0.5))
    assert R._in_battle_now_uncached() is False
