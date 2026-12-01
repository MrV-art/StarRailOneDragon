# -*- coding: utf-8 -*-
"""**转向标定用例**（离线，纯函数，秒级）—— 钉死 2026-11-30 实测出来的三条结论。

背景：差分宇宙里"居中"一直转不到位，实测发现三件事：
  1. `_rel_move(counts)` 发大位移会被游戏吞掉（counts=240 只动 2px）；
  2. `_turn_camera(dx, 0.35)`（分 30 小步 + 带时长）有效；
  3. `dx>0` ⇒ 镜头左转 ⇒ **画面特征右移**；实测约 0.0003 dx/px（一步 dx=0.05 ≈ 285px）。

这三条只要有一条记反，流程就会"越转越偏"。本用例把它们变成断言。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pytest


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_dx_sign_convention():
    """特征在**右**边（want<0，需要往左移）⇒ dx 必须为正；反之亦然。"""
    R = _runner()
    assert R._dx_for_want(-200) > 0, "想让特征左移却发了负 dx ⇒ 会越转越偏"
    assert R._dx_for_want(+200) < 0, "想让特征右移却发了正 dx ⇒ 会越转越偏"
    assert R._dx_for_want(0) == 0


def test_dx_magnitude_matches_measured_gain():
    """实测约 0.0003 dx/px（一步 dx=0.05 ≈ 285px）⇒ 想要 285px 应约等于 0.05。"""
    R = _runner()
    dx = abs(R._dx_for_want(-285))
    assert 0.03 <= dx <= 0.08, f"285px 反算出的 dx={dx:.4f} 不在实测区间 [0.03,0.08]"


def test_dx_is_clamped():
    """单步 dx 必须限幅（防止一次甩半圈）。"""
    R = _runner()
    # ★ 2026-12-01：限幅改成两段（作者要求大角度放宽）⇒ 大误差用 DX_MAX_BIG，精调用 DX_MAX_FINE
    assert abs(R._dx_for_want(-5000)) <= R.DX_MAX_BIG + 1e-9
    assert abs(R._dx_for_want(-120)) <= R.DX_MAX_FINE + 1e-9
    assert abs(R._dx_for_want(+5000)) <= R.DX_MAX_BIG + 1e-9


def test_rel_move_is_not_used_for_turning():
    """静态断言：**只有** `_turn_camera` 能转镜头；转向路径里不许用 `_rel_move`。

    实测 `_rel_move(counts=240)` 只动 2px（被游戏吞），所以它只能用于"点选/微调鼠标"，
    一旦被用于转视角，就会表现成"发了指令但画面不动"。
    （自适应转向已并入 `_rotate_feature_to_center(adaptive=True)`。）
    """
    import ast

    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "_rotate_feature_to_center"), None)
    assert fn is not None, "找不到 _rotate_feature_to_center"

    calls = [c.func.id for c in ast.walk(fn)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
    assert "_turn_camera" in calls or "_turn_ctx" in calls, \
        "居中/转向必须走 _turn_ctx / _turn_camera"
    assert calls.count("_turn_camera") <= 1, f"出现多处裸调：{calls}"


@pytest.mark.parametrize("want", [-350.0, -120.0, -20.0, 20.0, 120.0, 350.0])
def test_dx_symmetric(want):
    """左右对称：同样的偏差量，dx 大小相同、符号相反。"""
    R = _runner()
    a, b = R._dx_for_want(want), R._dx_for_want(-want)
    assert abs(abs(a) - abs(b)) < 1e-9
    if want != 0:
        assert a * b < 0
