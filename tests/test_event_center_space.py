# -*- coding: utf-8 -*-
"""**事件居中的坐标空间**离线单测（作者 2026-11-30 实机发现）。

bug：候选框来自 1920 归一化空间，`_center_on_candidate` 却用 4K 帧心算偏差
⇒ 4K 下偏差被放大 2 倍、角度也放大 2 倍（-212px → -1172px，-13° → -36.6°）
⇒ 转偏 ⇒ 走近时与事件"擦肩而过"。

本用例用假帧锁定这个不变式：**3840 宽帧 + 1920 空间候选 ⇒ 转的角度必须按 4K 像素算**。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture()
def runner_and_spy(monkeypatch):
    """替换抓帧/转视角/候选检测，记录实际转了多少度。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: dict[str, float] = {"turns": 0.0, "n": 0}

    monkeypatch.setattr(R, "_frame_grab", lambda: np.zeros((2160, 3840, 3), dtype=np.uint8))
    monkeypatch.setattr(R, "_interact_candidates_sorted", lambda self: [])

    def _fake_turn(reason, scope, dx, duration=0.35):
        calls["turns"] += float(dx) * 120.0      # dx → 度
        calls["n"] += 1
        return True

    monkeypatch.setattr(R, "_turn_ctx", _fake_turn)
    return R, calls


def test_center_uses_frame_space(runner_and_spy):
    """1920 空间里 cx=748（偏 -212px ⇒ 应转 ≈13.25°），不是 36.6°。"""
    R, calls = runner_and_spy
    box = ((700, 300), (796, 500))              # 1920 空间，中心 cx=748
    R._center_on_candidate(None, box)
    deg = calls["turns"]
    assert calls["n"] >= 1, "应当至少转一次"
    # 正确：err=-212px / 3840 * 120 = -6.6°?  不 —— 换算到 4K 后 err=-424px ⇒ 13.25°
    assert 12.0 <= abs(deg) <= 14.5, f"应转约 13.25°，实际 {deg:.2f}°（坐标没换算会到 36.6°）"


def test_center_no_turn_when_already_centered(runner_and_spy):
    """候选正好在 1920 空间中心（960）⇒ 换算后也在 4K 中心 ⇒ 不该转。"""
    R, calls = runner_and_spy
    box = ((912, 300), (1008, 500))             # 中心 cx=960
    R._center_on_candidate(None, box)
    assert calls["n"] == 0, f"已在中心却转了 {calls['n']} 次（{calls['turns']:.2f}°）"
