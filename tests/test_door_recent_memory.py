# -*- coding: utf-8 -*-
"""「刚见过睁眼门」记忆（2026-12-22 作者裁 A+C 的 C；run51/52/54「刚见过门」兜底）。

与 A（预扫尺度过滤）分工：A 修主根因（预扫选错尺度）；C 防**其它漏检场景**下
「门态 unknown ⇒ `_battle_step` 盲走 3s / 盲走分支 0.5s ⇒ 离门远去 ⇒ 8 步同结论 ⇒ 强制重置」。
做法：flow 每步算出 门态=open 就记 `(流程序号, 区域键)`；漏检后只有 `_DOOR_SEEN_OPEN_HOLD` 步内
    **原地重判、不盲走**，超预算或换区 ⇒ 恢复原行为（预算写死，防死循环）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_mark_and_recently_within_budget(monkeypatch):
    R = _R()
    R._DOOR_SEEN_OPEN.clear()
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "13/13|首领", raising=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    R._mark_door_seen_open()
    assert R._door_seen_recently() is True, "当步看到睁眼门后应算『刚见过』"
    monkeypatch.setattr(R, "_FLOW_SEQ", 10 + R._DOOR_SEEN_OPEN_HOLD, raising=False)
    assert R._door_seen_recently() is True, "预算内（最后一步）仍算『刚见过』"
    monkeypatch.setattr(R, "_FLOW_SEQ", 11 + R._DOOR_SEEN_OPEN_HOLD, raising=False)
    assert R._door_seen_recently() is False, "超预算必须恢复原行为（不能无限原地重判）"


def test_recent_false_when_seq_zero_or_area_changed(monkeypatch):
    R = _R()
    R._DOOR_SEEN_OPEN.clear()
    assert R._door_seen_recently() is False, "没记过 ⇒ False"
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "4/13|首领", raising=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 0, raising=False)
    R._mark_door_seen_open()
    assert R._door_seen_recently() is False, "流程序号为 0（未走 flow_step_once）⇒ 不启用"
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    R._mark_door_seen_open()
    monkeypatch.setattr(R, "_FLOW_SEQ", 11, raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "5/13|财富", raising=False)
    assert R._door_seen_recently() is False, "换区 ⇒ 旧记忆作废（不许拿上一区的门当理由原地不动）"
