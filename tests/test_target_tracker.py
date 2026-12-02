# -*- coding: utf-8 -*-
"""**目标跟踪器 + 转向闭环**离线用例（不碰游戏，秒级）。

钉住 2026-11-30 实测出来的行为，防止以后再改坏：

  1. `predict(dx>0)` ⇒ 特征 x **变小**（画面内容左移）= 镜头左转；
  2. 多次 `update` 后，增益 `v` 应**自适应**到实测量级（≈5700 px / 单位 dx）；
  3. 指纹变了 ⇒ 状态清零（换目标）；
  4. `miss()` 累加；`likely_centered()` 能把"看不见"判成"可能已居中"；
  5. **闭环收敛**：给定一个响应 `k=5700 px/dx` 的假相机，控制器应在 ≤4 步内收敛且不过冲摆动。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pytest

from sr_od.app.div_uni.m7a_port.door_tracker import DoorTracker, TargetTracker, same_fp


def test_alias_is_same_class():
    assert TargetTracker is DoorTracker


def test_predict_sign_matches_measurement():
    """dx>0 ⇒ 镜头左转 ⇒ 特征 x 减小（实测：dx=-0.0284 时特征 +74px）。"""
    t = TargetTracker()
    t.update(1000.0, 0.0)
    x_after_pos = t.predict(+0.05)
    assert x_after_pos < 1000.0, "dx>0 应该让特征左移（x 变小）"

    t2 = TargetTracker()
    t2.update(1000.0, 0.0)
    x_after_neg = t2.predict(-0.05)
    assert x_after_neg > 1000.0, "dx<0 应该让特征右移（x 变大）"


def test_gain_adapts_to_measured_scale():
    """真值 k=5700 px/dx：反复 update 后 v 应收敛到同一量级。"""
    t = TargetTracker()
    t.update(960.0, 0.0)                       # 先建立状态
    x_true = 960.0
    k_true = 5700.0
    for _ in range(12):
        dx = 0.02
        x_true -= k_true * dx                  # dx>0 ⇒ 真实 x 减小
        t.predict(dx)
        t.update(x_true, dx)                   # 观测校正
    assert 3000.0 <= t.v <= 9000.0, f"v={t.v:.0f} 没跟上实测 5700 的量级"


def test_fingerprint_change_resets_state():
    t = TargetTracker()
    fp_a = (170, 220, (110, 85, 127))
    fp_b = (240, 330, (200, 30, 30))           # 宽高、颜色都不同 ⇒ 换了目标
    assert not same_fp(fp_a, fp_b)
    t.observe(1000.0, 0.0, fp=fp_a)
    assert t.x is not None
    t.observe(500.0, 0.0, fp=fp_b)
    assert t.x == pytest.approx(500.0, abs=60), "换目标后应先清零再校正到新位置"


def test_same_fp_tolerance():
    a = (170, 220, (110, 85, 127))
    b = (178, 228, (115, 90, 130))             # 宽高差 <5%，颜色差 ≤5
    assert same_fp(a, b), "同一目标小幅变化应判为同一个"


def test_miss_and_likely_centered():
    """丢失但误差小 ⇒ 判"可能已居中"。

    ★ 2026-12-02（作者裁定 A）：**数值改用参考空间（4K）**。
      原来写 965.0 —— 那是 1920 空间里"离中心 5px"的值；
      tracker 的 center 已从 960 改成 1920（4K 中心）⇒ 965 变成"离中心 955px"，
      用例就红了。现在用 1935.0（离 4K 中心 15px），语义不变。
    """
    t = TargetTracker()
    assert t.center == 1920.0, f"tracker 中心必须是 4K 参考中心，实得 {t.center}"
    t.update(1935.0, 0.0)                      # 离中心 15px（参考空间）
    t.predict(0.0)
    t.miss()
    assert t.misses == 1
    assert t.likely_centered(tol_px=30.0), "丢失但误差小 ⇒ 应判'可能已居中'"


def test_clear_resets():
    t = TargetTracker()
    t.update(1200.0, 0.0)
    t.clear()
    assert t.x is None and t.misses == 0 and t.fp is None


def test_closed_loop_converges_without_oscillation():
    """闭环仿真：假相机 k=5700 px/dx，控制器按在线标定发 dx，应 ≤4 步收敛到死区。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    t = TargetTracker()
    k_true = 5700.0
    center = 960.0
    cx = 1500.0                                # 目标在右边 540px
    t.update(cx, 0.0)

    dead = 0.015 * 1920
    steps = []
    for i in range(6):
        want = center - t.x                       # 希望特征移动多少（>0 = 往右）
        if abs(want) <= dead:
            break
        dx = R._dx_for_want(want)
        # 真相机行为：dx>0 ⇒ 镜头右转 ⇒ 特征左移（实测）
        cx = cx - k_true * dx
        t.predict(dx)
        t.update(cx, dx)
        steps.append((i + 1, round(want, 1), round(dx, 4), round(cx, 1)))

    final_err = abs(t.x - center)
    assert final_err <= dead * 3, f"6 步内没收敛：轨迹={steps} 最终误差={final_err:.1f}"
    assert len(steps) <= 4, f"收敛太慢：{steps}"
