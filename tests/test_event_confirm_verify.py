# -*- coding: utf-8 -*-
"""事件选项「确认成功」必须以**页面真的变了**为判据（2026-12-17 实机 09:02「一抹色彩」死循环）。

事故：该事件页 3 个选项（淡金色。/ 血红色。/ 深灰色。）里**只有血红色带 ❇** ⇒
`_event_options_right()` 只认出 1 个选项；而「确定」药丸画在**当前选中行内右下**，
默认选中「深灰色」⇒「确定」一直都在 ⇒ `_event_option_pick()` 的
「看到确定就算选中」是**假成功** ⇒ 点完 确定 页面没动 ⇒ 主循环又翻页（▼@1585,719 落进深灰色行）
⇒ 20 分钟死循环。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_event_options_accept_title_rows_without_marker(monkeypatch):
    """选项标题行（短、以「。」结尾、不带 ❇）也要算选项 —— 否则只认出 1 个。"""
    R = _R()
    rows = [
        ("淡金色。", 0.74, 0.292),
        ("获得300宇宙碎片。", 0.75, 0.329),
        ("血红色。", 0.737, 0.456),
        ("获得3个随机1-2星奇物。", 0.75, 0.494),
        ("深灰色。", 0.74, 0.621),
        ("获得3个随机1-2星祝福。", 0.75, 0.660),
    ]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows))
    opts = R._event_options_right()
    assert [t for (_x, _y, t) in opts] == ["淡金色。", "血红色。", "深灰色。"]


def _patch_pick(monkeypatch, R, kind_seq):
    """把 _event_option_pick 的外部依赖全部打桩（新契约：成功后 `_screen_kind() != event_panel`）。"""
    calls = {"click": [], "sleep": 0}
    monkeypatch.setattr(R, "_event_options_right", lambda *a, **k: [(0.737, 0.456, "❇血红色。")])
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: calls["click"].append((round(x, 3), round(y, 3))) or True)
    monkeypatch.setattr(R, "_reveal_event_confirm", lambda *a, **k: True)
    monkeypatch.setattr(R, "_find_confirm_point_ref", lambda *a, **k: (1701, 763))
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: np.zeros((1080, 1920, 3), dtype=np.uint8))
    it = iter(kind_seq)
    last = [kind_seq[0]]

    def _kind(*a, **k):
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]

    monkeypatch.setattr(R, "_screen_kind", _kind)
    monkeypatch.setattr(R.time, "sleep", lambda *_a, **_k: calls.__setitem__("sleep", calls["sleep"] + 1))
    return calls

def test_pick_requires_page_change(monkeypatch):
    """点完确定后界面仍是 event_panel、阶段行也没回来 ⇒ 不许报成功。"""
    R = _R()
    calls = _patch_pick(monkeypatch, R, ["event_panel"] * 8)
    ok, why = R._event_option_pick(max_tries=2)
    assert ok is False
    assert why == R.BLOCKED_EVENT_OPTION_UNCONFIRMABLE
    # 2 次尝试 × (点选项 + 点确定)
    assert len(calls["click"]) == 4

def test_pick_succeeds_when_panel_changes(monkeypatch):
    """点完确定后界面变成 reward_popup（离开事件页）⇒ 成功。"""
    R = _R()
    calls = _patch_pick(monkeypatch, R, ["reward_popup"])
    ok, why = R._event_option_pick(max_tries=3)
    assert ok is True
    assert "选了第 1 项" in why
    assert len(calls["click"]) == 2

def test_event_select_roi_covers_selected_row_pill():
    """「确定」药丸在选中行内右下（实测 y=0.707）⇒ ROI 的下沿必须够到它。"""
    from sr_od.app.div_uni.m7a_port import event_select as ES

    assert ES.OPTION_PANEL_ROI[1] + ES.OPTION_PANEL_ROI[3] >= 0.72
    assert ES.OPTION_Y_TOL >= 0.12


def test_stage_text_event_title_is_not_recovery(monkeypatch):
    """'差分宇宙 事件' 不是阶段行恢复（`_stage_text()` 本身有空串校验；必须 `_stage_key()` 解析得出）。"""
    R = _R()
    _patch_pick(monkeypatch, R, ["event_panel"] * 8)
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "差分宇宙 事件")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None)
    ok, why = R._event_option_pick(max_tries=2)
    assert ok is False
    assert why == R.BLOCKED_EVENT_OPTION_UNCONFIRMABLE
