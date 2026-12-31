# -*- coding: utf-8 -*-
"""2026-12-31（作者裁定 A）：事件页拆状态 —— event_story（剧情文本页）/ event_options（选项页）。

旧 `event_panel` 一个状态：`_event_options_right()` 在剧情文本页把正文短句（'相对。'/'塔奧牌。'）
当选项 ⇒ `_event_option_pick` 连点 10 次 BLOCKED_EVENT_OPTION_UNCONFIRMABLE（16:13 事件「冒牌眷属」~100s）。
现在 `_screen_kind` 按画面判：有 ❇ 选项 或 有 确定/确认 按钮（rx≥0.72, 0.45≤ry≤0.92）⇒ event_options；
否则 ⇒ event_story（flow 只推进一步：定位按钮 / 点 ▼ 翻页）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

ROWS_STORY = [
    ("差分宇宙", 0.074, 0.046), ("事件", 0.067, 0.072),
    ("模拟宇宙", 0.722, 0.509),
    ("你走进阴暗的档案资料馆，库存史料散发出腐朽的气息", 0.821, 0.543),
    ("事件", 0.109, 0.876), ("一抹色彩", 0.142, 0.906),
]
ROWS_OPTIONS = [
    ("差分宇宙", 0.074, 0.046), ("事件", 0.067, 0.072),
    ("模拟宇宙", 0.722, 0.509), ("❇选项一", 0.80, 0.34), ("❇选项二", 0.80, 0.57),
    ("确定", 0.886, 0.642),
]


def _patch_rows(monkeypatch, rows):
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(rows))
    monkeypatch.setattr(R, "_ocr_line", lambda *a, **k: "", raising=False)
    return R


def test_event_story_detected(monkeypatch):
    R = _patch_rows(monkeypatch, ROWS_STORY)
    assert R._screen_kind(None) == "event_story"


def test_event_options_detected(monkeypatch):
    R = _patch_rows(monkeypatch, ROWS_OPTIONS)
    assert R._screen_kind(None) == "event_options"


def test_event_confirm_only_is_options(monkeypatch):
    """没有 ❇ 但有 确定 按钮 ⇒ 也是 event_options。"""
    rows = list(ROWS_STORY) + [("确定", 0.886, 0.642)]
    R = _patch_rows(monkeypatch, rows)
    assert R._screen_kind(None) == "event_options"


def _flow_env(monkeypatch, kind):
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: object(), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: kind, raising=False)
    monkeypatch.setattr(R, "_find_event_titles", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_note_action", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_oracle_step_check", lambda *a, **k: None, raising=False)
    return R


def test_flow_event_story_branch(monkeypatch):
    R = _flow_env(monkeypatch, "event_story")
    calls = []
    monkeypatch.setattr(R, "_event_story_step", lambda: calls.append(1) or True)
    out = R._flow_step_once_raw()
    assert "event_story" in out and calls == [1], out


def test_flow_event_options_branch(monkeypatch):
    R = _flow_env(monkeypatch, "event_options")
    calls = []
    monkeypatch.setattr(R, "_event_option_pick", lambda *a, **k: calls.append(1) or (True, "选了第 1 项"))
    out = R._flow_step_once_raw()
    assert "event_options" in out and calls == [1], out
