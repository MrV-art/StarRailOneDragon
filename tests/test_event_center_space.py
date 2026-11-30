# -*- coding: utf-8 -*-
"""**事件居中的坐标空间**离线单测（作者 2026-11-30 实机发现）。

bug 1（本次锁死）：候选框来自 1920 归一化空间，旧实现拿 4K 帧心算偏差
⇒ 偏差/角度都被放大 2 倍（-212px→-1172px，13°→36.6°）⇒ 转偏 ⇒ 走近时"擦肩而过"。

bug 2（符号反）：我另写的开环角度把方向搞反（r117：候选 1496→781，越转越远）。
⇒ 现在 `_center_on_candidate` **不再自己算角度**，改为复用门居中的
   `_rotate_feature_to_center`（同号方向 + 在线增益 + 单步上限 1/4 屏）。
   所以本用例只锁"**坐标换算**"这一条不变式；方向/收敛交给那套已被门验证过的机器。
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
def spy(monkeypatch):
    """拦截 _rotate_feature_to_center，记录它收到的 box0 与 getter 返回。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    seen: dict = {"box0": None, "got": None, "called": 0}

    monkeypatch.setattr(R, "_frame_grab", lambda: np.zeros((2160, 3840, 3), dtype=np.uint8))
    monkeypatch.setattr(R, "_interact_candidates_sorted",
                        lambda self: [((700, 300), (796, 500))])   # 1920 空间，cx=748

    def _fake_rotate(getter, tol_ratio=0.02, max_iters=12, settle=0.06,
                     label="feature", box0=None):
        seen["called"] += 1
        seen["box0"] = box0
        seen["got"] = getter()
        return True

    monkeypatch.setattr(R, "_rotate_feature_to_center", _fake_rotate)
    return R, seen


def test_candidate_box_is_scaled_to_frame_space(spy):
    """1920 空间 cx=748 ⇒ 交给居中机器的框中心必须是 1496（4K 空间）。"""
    R, seen = spy
    R._center_on_candidate(None, ((700, 300), (796, 500)))
    assert seen["called"] == 1
    x1, y1 = seen["box0"][0]
    x2, y2 = seen["box0"][1]
    cx = (x1 + x2) / 2.0
    assert abs(cx - 1496.0) <= 2, f"box0 中心应为 1496，实际 {cx:.0f}（没换算会停在 748）"
    assert abs(y1 - 600.0) <= 2 and abs(y2 - 1000.0) <= 2, "纵向也要换算"


def test_getter_also_returns_frame_space(spy):
    """getter（每轮重检）返回的框同样必须换算到 4K 空间。"""
    R, seen = spy
    R._center_on_candidate(None, ((700, 300), (796, 500)))
    (gx1, gy1), (gx2, gy2) = seen["got"]
    assert abs((gx1 + gx2) / 2.0 - 1496.0) <= 2, "getter 返回的框没换算到 4K 空间"
    assert abs(gy1 - 600.0) <= 2


def test_tolerance_is_not_too_tight():
    """容差是比例（2% 屏宽），4K 下等于 ~77px —— 不允许退回成 60px 绝对值。"""
    import inspect

    from sr_od.app.div_uni.m7a_port import runner as R

    sig = inspect.signature(R._center_on_candidate)
    assert "tol_ratio" in sig.parameters, "居中必须用比例容差"
    default = sig.parameters["tol_ratio"].default
    assert abs(default - 0.02) < 1e-9, f"tol_ratio 默认值应为 0.02，实际 {default}"
