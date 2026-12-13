# -*- coding: utf-8 -*-
"""B 治本的回归：legacy 星球坐标必须与 entry 单一来源一致。

事故（2026-12-13 11:09 影子跑）：`div_uni_auto.GUIDE_PLANET_XY=(1200,420)` 点空，
导致「星球图标未命中 → 退回固定坐标 → 仍在收容舱段 → 一条龙进不去差分宇宙」。
实测正确值：4K (1152, 406) = `entry.GUIDE_PLANET_STD (576,203) × 2`。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _du():
    import div_uni_auto

    return div_uni_auto


def _entry():
    from sr_od.app.div_uni.m7a_port import entry

    return entry


def test_planet_xy_derives_from_entry():
    """legacy 的坐标必须由 entry 派生（单一来源），不许自己写死。"""
    got = _du()._guide_planet_xy()
    std = _entry().GUIDE_PLANET_STD
    assert got == (std[0] * 2, std[1] * 2), f"{got} != {std}×2"
    assert got == (1152, 406), f"实测值应为 (1152,406)，实际 {got}"


def test_legacy_constant_not_the_old_wrong_value():
    """旧的错值 (1200,420) 不许再出现（它偏 48px，点了没反应）。"""
    assert _du().GUIDE_PLANET_XY != (1200, 420)
    assert _du().GUIDE_PLANET_XY == _du()._guide_planet_xy()


def test_fallback_uses_function_not_constant():
    """兜底点击必须调 `_guide_planet_xy()`，防有人直接点老常量。"""
    src = (_ROOT / "src/sr_od/app/div_uni/div_uni_auto.py").read_text(encoding="utf-8")
    assert "_pxy = _guide_planet_xy()" in src, "兜底点击没有走单一来源函数"
    assert "click_phys(GUIDE_PLANET_XY[0], GUIDE_PLANET_XY[1]" not in src, \
        "还在直接点 GUIDE_PLANET_XY"
