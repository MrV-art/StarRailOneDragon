# -*- coding: utf-8 -*-
"""居中死区回归：@4K 必须是 60px（旧值 154px 导致"门偏 130px 也判已居中 ⇒ 从不转视角"）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _tol(width: int, tol_ratio=None) -> float:
    """复刻 _rotate_feature_to_center 里的死区计算（同一公式）。"""
    R = _runner()
    if tol_ratio is not None:
        return max(24.0, tol_ratio * width * 2.0)
    return max(24.0, R.CENTER_TOL_PX_1080 * width / 1920.0)


def test_tolerance_at_4k_is_about_60px():
    t = _tol(3840)
    assert 55 <= t <= 65, f"@4K 死区应约 60px，实际 {t}"


def test_tolerance_at_1920_is_about_30px():
    t = _tol(1920)
    assert 28 <= t <= 32, f"@1920 死区应约 30px，实际 {t}"


def test_130px_offset_is_not_centered_at_4k():
    """实机那轮的偏差 -110~-130px **必须**判成「未居中」，否则一次都不会转。"""
    t = _tol(3840)
    for err in (-110, -120, -130, -150):
        assert abs(err) > t, f"偏差 {err}px 被当成已居中（死区 {t}）⇒ 又不转视角了"


def test_explicit_tol_ratio_still_works():
    """显式传 tol_ratio 时仍走旧公式（给特殊场景留口子）。"""
    assert _tol(3840, tol_ratio=0.02) == pytest.approx(153.6)


def test_constant_is_defined():
    R = _runner()
    assert R.CENTER_TOL_PX_1080 == pytest.approx(30.0)
