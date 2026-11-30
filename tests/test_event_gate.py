# -*- coding: utf-8 -*-
"""**事件候选闸门用例**（离线）—— 钉住 2026-11-30 实测出来的两个真问题：

1. 假目标夺权：flow#7 把 `w56xh102`、灰度均值 `(69,68,68)`、贴在 x=271 的小框
   当成事件，`switched` 直接把"已贴到事件"的跟踪状态清零。
2. 候选全被滤掉时崩溃：`box=None` 后仍取 `box[0][0]` ⇒ TypeError。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _r():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _fake_frame(w: int = 3840, h: int = 2160, color=(120, 90, 140),
                colorful: bool = False) -> np.ndarray:
    """假帧：colorful=True 时画彩色块（模拟事件画心，S/CF 都够高）。"""
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = color
    if colorful:
        rng = np.random.default_rng(7)
        for _ in range(40):
            x = int(rng.integers(0, max(1, w - 80)))
            y = int(rng.integers(0, max(1, h - 80)))
            c = tuple(int(v) for v in rng.integers(30, 255, size=3))
            img[y:y + 80, x:x + 80] = c
    return img


def _box(cx: float, cy: float, w: float, h: float):
    return ((cx - w / 2, cy - h / 2), (cx + w / 2, cy + h / 2))


def test_plausible_accepts_real_event():
    """真事件（185×307、cx=1149、紫色）必须通过。"""
    R = _r()
    frame = _fake_frame(color=(128, 88, 115), colorful=True)   # 彩色画心
    fp = R._box_fingerprint(frame, _box(1149, 300, 185, 307))
    assert R._ev_plausible(_box(1149, 300, 185, 307), fp) is True


def test_plausible_rejects_small_dark_edge_box():
    """实测假框：56×102、灰度 (69,68,68)、cx=271 ⇒ 必须被拒。"""
    R = _r()
    frame = _fake_frame(color=(68, 68, 69))
    fp = R._box_fingerprint(frame, _box(271, 200, 56, 102))
    assert R._ev_plausible(_box(271, 200, 56, 102), fp) is False


@pytest.mark.parametrize("cx", [80.0, 1900.0])
def test_plausible_rejects_edge_positions(cx):
    """贴左右边缘的候选一律拒绝（事件不会长在画面边角上）。"""
    R = _r()
    frame = _fake_frame()
    fp = R._box_fingerprint(frame, _box(cx, 300, 180, 300))
    assert R._ev_plausible(_box(cx, 300, 180, 300), fp) is False


def test_plausible_rejects_gray_color():
    """灰度（R≈G≈B）不是事件画框。"""
    R = _r()
    frame = _fake_frame(color=(70, 70, 70))
    fp = R._box_fingerprint(frame, _box(1000, 300, 180, 300))
    assert R._ev_plausible(_box(1000, 300, 180, 300), fp) is False


def test_pick_returns_none_when_all_rejected():
    """所有候选都不可信 ⇒ _pick_event_box 必须返回 box=None（调用方据此"不动作"）。"""
    R = _r()
    frame = _fake_frame(color=(60, 60, 60))
    bad = [_box(100, 200, 50, 90), _box(1850, 300, 60, 100)]
    box, fp, why = R._pick_event_box(frame, bad, None)
    assert box is None, f"假框不该被选中：{box}"
    assert why in ("none", "filtered", "pending")


def test_pick_prefers_center_when_no_lock():
    """没有锁定时，多个合法候选里取最靠中心的那个。"""
    R = _r()
    frame = _fake_frame(color=(128, 90, 116), colorful=True)
    boxes = [_box(700, 300, 180, 300), _box(1000, 300, 180, 300)]
    box, _fp, why = R._pick_event_box(frame, boxes, None)
    assert box is not None
    cx = (box[0][0] + box[1][0]) / 2
    assert abs(cx - 1000) < 1, f"应该选更靠中心(1000)的那个，实际 cx={cx}"
    assert why in ("new", "same")
