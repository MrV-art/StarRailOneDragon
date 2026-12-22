# -*- coding: utf-8 -*-
"""2026-12-21：战斗中把「自动战斗 / 二倍速」点到开（`runner._ensure_battle_toggles`）。

run40 实机（作者 01:15）：战斗是「一倍速 + 手动」，脚本只会反复平A，不开自动/二倍速。
判据：**只对识别为 off 的开关点一次**（slashed＝不可调 / unknown 不点）；点后重读确认。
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


def _patch(monkeypatch, R, auto_seq, speed_seq, clicks):
    from sr_od.app.div_uni.m7a_port import battle_ui

    def _mk(seq):
        it = list(seq)

        def fn(frame=None):
            return it.pop(0) if len(it) > 1 else it[0]

        return fn

    monkeypatch.setattr(battle_ui, "auto_battle_state", _mk(auto_seq))
    monkeypatch.setattr(battle_ui, "speed_state", _mk(speed_seq))
    monkeypatch.setattr(R, "_send_click_norm",
                        lambda x, y: clicks.append((round(x, 4), round(y, 4))) or True)
    monkeypatch.setattr(R, "_in_battle_now", lambda *a, **k: True)   # 2026-12-22：点击前复核（默认视为仍在战斗）
    monkeypatch.setattr(R.time, "sleep", lambda s: None)


def test_clicks_only_off_then_verifies(monkeypatch):
    R = _R()
    clicks = []
    _patch(monkeypatch, R, [("off", 0.5), ("on", 0.9)], [("slashed", 0.9)], clicks)
    out = R._ensure_battle_toggles("t")
    assert clicks == [(0.9225, 0.06)], clicks          # 只点自动（off）；二倍速 slashed 不点
    assert "自动 off→点→on" in out and "二倍速=slashed" in out, out


def test_unknown_and_slashed_not_clicked(monkeypatch):
    R = _R()
    clicks = []
    _patch(monkeypatch, R, [("unknown", 0.1)], [("unknown", 0.1)], clicks)
    R._ensure_battle_toggles("t")
    assert clicks == [], clicks
    clicks2 = []
    _patch(monkeypatch, R, [("on", 0.9)], [("off", 0.5), ("on", 0.9)], clicks2)
    out = R._ensure_battle_toggles("t")
    assert clicks2 == [(0.865, 0.06)], clicks2          # 只点二倍速
    assert "二倍速 off→点→on" in out, out


def test_reset_bails_out_when_in_main(monkeypatch):
    """run40：玩家手动退出对局 ⇒ 界面=main ⇒ 重置不空等 90s，直接交回入口链。"""
    R = _R()
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "main")
    ok, detail = R._reset_position_closed(timeout=5.0)
    assert ok is False and "IN_MAIN" in detail, (ok, detail)


def test_battle_ui_default_frame_uses_runner_grab(monkeypatch):
    """默认取帧不能走 auto.screenshot()（那是 PIL Image 属性、不可调用，一直抛 TypeError 被吞）。

    2026-12-21 run41：`_ensure_battle_toggles` 静默 unknown ⇒ 不点 ⇒ 全程一倍速手动。
    """
    import cv2

    from sr_od.app.div_uni.m7a_port import battle_ui

    R = _R()
    img = cv2.imread(str(_ROOT / "tests" / "data" / "battle_ui" / "off_00.jpg"))
    assert img is not None
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: img)
    st, sc = battle_ui.auto_battle_state()
    assert st == "off", (st, sc)
    st2, _ = battle_ui.speed_state()
    assert st2 == "off", st2


def test_loop_does_not_force_reset_while_in_battle():
    """战斗中「只观察」不算卡住：`_our_loop` 的 escalate 必须先 `_in_battle_now()` 再决定重置。"""
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    assert "卡住但仍在战斗中 ⇒ 不强制重置" in src
    assert "if _in_battle_now():" in src

def test_no_click_when_switched_to_choice_overlay(monkeypatch):
    """2026-12-22（run52 实机 ×2）：步首是战斗帧，读开关时画面已切到「选择祝福/奇迹」页 ⇒ 不点。
    修前：点在 (0.865,0.06) 正好命中「查看祝福与方程」→ 展开「拥有祝福/方程」浮层 → unknown 卡 165s 强制重置。
    """
    R = _R()
    clicks = []
    _patch(monkeypatch, R, [("off", 0.9)], [("off", 0.9)], clicks)
    monkeypatch.setattr(R, "_in_battle_now", lambda *a, **k: False)
    out = R._ensure_battle_toggles("战斗中")
    assert clicks == [], clicks
    assert "不在战斗" in out, out
