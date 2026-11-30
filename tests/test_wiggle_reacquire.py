# -*- coding: utf-8 -*-
"""**抖动重捕**用例（离线）—— 不碰游戏：打桩 `_turn_ctx`，用假 getter 序列验证逻辑。

钉住 2026-11-30 定下的三条：
  1. 净转角为 0（-dx → +2dx → -dx），不会把方向转歪；
  2. 抓到就**立刻停**，不再继续抖；
  3. 每个目标有预算（≤2 次），用尽后不再抖动。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _r():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _patch_turn(monkeypatch, R) -> list:
    """把 _turn_ctx 打桩，记录每次发的 dx；把 sleep 也打桩（不真的等）。"""
    seen: list = []

    def fake_turn(reason, scope, dx, *a, **k):
        seen.append(round(float(dx), 4))
        return True

    monkeypatch.setattr(R, "_turn_ctx", fake_turn)
    monkeypatch.setattr(R.time, "sleep", lambda *_a, **_k: None)
    return seen


def test_wiggle_net_zero_and_stops_on_first_hit(monkeypatch):
    """第 2 下抓到 ⇒ 序列必须是 [-dx, +2dx]（不再发第 3 下），且净转角可回正。"""
    R = _r()
    R._WIGGLE_USED.clear()
    turns = _patch_turn(monkeypatch, R)

    seq = iter([None, ("BOX", 2), None])
    box, note = R._wiggle_reacquire(lambda: next(seq), label="t", key="fp1")

    assert box == ("BOX", 2), f"应在第 2 下抓到，实际 box={box}"
    assert "第 2 下" in note
    assert turns == [-R.WIGGLE_DX, 2 * R.WIGGLE_DX], f"转向序列不对：{turns}"


def test_wiggle_returns_none_after_three_misses(monkeypatch):
    """3 下都没抓到 ⇒ 返回 None，且确实发了 3 次（净回正）。"""
    R = _r()
    R._WIGGLE_USED.clear()
    turns = _patch_turn(monkeypatch, R)

    box, note = R._wiggle_reacquire(lambda: None, label="t", key="fp2")
    assert box is None
    assert "3 下" in note
    assert len(turns) == 3, turns
    assert abs(sum(turns)) < 1e-9, f"净转角应为 0，实际 {sum(turns)}"


def test_wiggle_budget_blocks_after_two_tries(monkeypatch):
    """同一个 key 抖动 2 次后，第 3 次直接返回"预算用尽"，不再发转向。"""
    R = _r()
    R._WIGGLE_USED.clear()
    turns = _patch_turn(monkeypatch, R)

    for _ in range(R.WIGGLE_BUDGET):
        R._wiggle_reacquire(lambda: None, label="t", key="fp3")
    before = len(turns)
    box, note = R._wiggle_reacquire(lambda: None, label="t", key="fp3")

    assert box is None
    assert "预算" in note
    assert len(turns) == before, "预算用尽后不该再发转向"


def test_wiggle_first_step_hit_does_not_overshoot(monkeypatch):
    """第 1 下就抓到 ⇒ 只发一次 -dx（后面两下不发），避免多余转动。"""
    R = _r()
    R._WIGGLE_USED.clear()
    turns = _patch_turn(monkeypatch, R)

    box, _note = R._wiggle_reacquire(lambda: ("HIT",), label="t", key="fp4")
    assert box == ("HIT",)
    assert turns == [-R.WIGGLE_DX], f"只该发一次，实际 {turns}"
