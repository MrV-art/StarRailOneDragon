# -*- coding: utf-8 -*-
"""优化 12（2026-12-30）：`_in_battle_now()` 的界面否决**只在出现战斗 HUD 词时才问**。

开怪循环里大多数询问是"还没进战"（HUD 区没有任何战斗词）—— 原来每次都先 `detect_state()`
（整帧 OCR + is_in_run，~1s+）再判，纯浪费。现在：无战斗词 ⇒ 直接 False（不问 detect_state）；
有战斗词 ⇒ 照旧做否决（选卡/暂停/弹窗/选站点在场 ⇒ False）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


class _FakeJudge:
    def __init__(self, val=False):
        self.val = val

    def decide(self, txt):
        return SimpleNamespace(value=self.val, changed=False, cue="", veto="")


def test_no_hud_cue_skips_detect_state(monkeypatch):
    from sr_od.app.div_uni.m7a_port import ui_flow

    R = _R()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: [("确定", 0.9, 0.9)])
    monkeypatch.setattr(R, "_BATTLE_JUDGE", _FakeJudge(False))
    called = []
    monkeypatch.setattr(ui_flow, "detect_state", lambda: called.append(1) or "choice")
    assert R._in_battle_now() is False
    assert called == [], "无战斗词不该问 detect_state（界面否决）"


def test_hud_cue_still_vetoed_by_ui(monkeypatch):
    from sr_od.app.div_uni.m7a_port import ui_flow

    R = _R()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: [("我方行动中", 0.93, 0.92)])
    called = []
    monkeypatch.setattr(ui_flow, "detect_state", lambda: called.append(1) or "choice")
    assert R._in_battle_now() is False, "界面=choice ∈ 否决集合 ⇒ 不算战斗中"
    assert called == [1]


def test_hud_cue_without_veto_is_battle(monkeypatch):
    from sr_od.app.div_uni.m7a_port import ui_flow

    R = _R()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: [("我方行动中", 0.93, 0.92)])
    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    assert R._in_battle_now() is True
