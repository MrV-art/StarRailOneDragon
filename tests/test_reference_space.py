# -*- coding: utf-8 -*-
"""**参考空间契约**回归用例（作者 2026-12-01 裁定 A：参考空间 = 4K）。

为什么需要：2026-12-01 实机踩过「4K 的 cx 当 1920 用」——
门的 cx=3217 却被减 960，err 虚高一倍，dx 次次撞上限，转向空转两轮。
这组用例把"坐标系只能有一套"钉死。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FIX = ROOT / "tests" / "fixtures" / "ui"


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_ref_space_is_4k_and_center_matches():
    R = _runner()
    assert (R.REF_W, R.REF_H) == (3840, 2160), "参考空间必须是 4K"
    assert R.REF_CX == 1920, "参考空间中心必须是画面正中"
    # 死区 = 1.5% 参考宽度（≈57px@4K，≈28px@1920）：和旧行为等价
    assert R.REF_DEAD_RATIO == pytest.approx(0.015)
    assert int(R.REF_DEAD_RATIO * R.REF_W) == 57


def test_ratio_constants_derive_to_expected_pixels():
    R = _runner()
    # 事件框 x 范围：比例 × 参考宽（4K）—— 语义是"屏幕宽度的 10.4%~89.6%"
    assert R.EV_X_RATIO[0] * R.REF_W == pytest.approx(399, abs=2)
    assert R.EV_X_RATIO[1] * R.REF_W == pytest.approx(3441, abs=2)
    # 同一个比例在旧 1920 空间里恰好是 200~1720（说明比例语义与旧常量等价）
    assert R.EV_X_RATIO[0] * 1920 == pytest.approx(200, abs=1)
    assert R.EV_X_RATIO[1] * 1920 == pytest.approx(1720, abs=1)
    # 标题牌范围：比例 × 参考宽 = 288~1632
    assert R.TITLE_X_RANGE == (576, 3264), f"实际 {R.TITLE_X_RANGE}"
    assert R.TITLE_X_RANGE[0] == pytest.approx(R.TITLE_X_RATIO[0] * R.REF_W, abs=1)
    assert R.TITLE_Y_MAX == int(R.TITLE_Y_MAX_RATIO * R.REF_H)


def test_ref_assert_rejects_non_reference_coords():
    R = _runner()
    # 参考空间内通过
    assert R._ref_assert_cx(0) == 0
    assert R._ref_assert_cx(R.REF_W) == R.REF_W
    # 超出参考空间必须断言失败（这就是今天那类 bug 的兜底）
    with pytest.raises(AssertionError):
        R._ref_assert_cx(R.REF_W + 1, "测试")
    with pytest.raises(AssertionError):
        R._ref_assert_cx(-5, "测试")


def test_to_ref_upscales_small_frame_and_keeps_4k():
    R = _runner()
    small = np.zeros((1080, 1920, 3), np.uint8)
    big = R._to_ref(small)
    assert big.shape[:2] == (R.REF_H, R.REF_W), f"上采样后应为 4K，实际 {big.shape[:2]}"
    same = np.zeros((R.REF_H, R.REF_W, 3), np.uint8)
    assert R._to_ref(same) is same, "已是 4K 时应零拷贝返回"


@pytest.mark.parametrize("name", ["in_run__事件在正面_标题牌1.png", "item_desc__星琼说明.png"])
def test_detection_outputs_are_in_reference_space(name):
    """真实 4K 帧上跑检测：输出来源必须在参考空间内（不能是 1920 空间）。"""
    p = FIX / name
    if not p.is_file():
        pytest.skip(f"缺用例图 {name}")
    R = _runner()
    frame = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    # 用例图可能是 1600/1920 宽的截图 ⇒ 统一换算进参考空间（这本身就是在测 _to_ref）
    frame = R._to_ref(frame)
    assert frame.shape[:2] == (R.REF_H, R.REF_W)
    for (_x, y) in R._find_event_titles(bgr=frame):
        R._ref_assert_cx(_x, f"{name} 标题牌")
        assert 0 <= y <= R.REF_H
