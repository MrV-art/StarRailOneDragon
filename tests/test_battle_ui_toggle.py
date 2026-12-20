# -*- coding: utf-8 -*-
"""战斗右上角开关状态：离线回归（真机帧，不碰游戏）。

作者 2026-12-12 规则：黄=开（正常）／白可调=被关（要处理）／划掉不可调=强制（正常）。
本期只做「黄=开」的确认，其余返回 unknown（绝不盲点）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

DATA = _HERE / "data"


def _cv2():
    return pytest.importorskip("cv2")


def _ui():
    from sr_od.app.div_uni.m7a_port import battle_ui

    return battle_ui


def _frame(name: str, size=(1920, 1080)):
    cv2 = _cv2()
    f = DATA / name
    if not f.is_file():
        pytest.skip(f"缺帧：{name}")
    img = cv2.imread(str(f))
    assert img is not None
    if img.shape[1] > 2200:
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    return img


def test_template_asset_exists():
    ui = _ui()
    import os

    assert os.path.isfile(ui.AUTO_ON_TEMPLATE), f"缺模板：{ui.AUTO_ON_TEMPLATE}"


def test_auto_battle_on_is_detected():
    """终结技帧里自动战斗是金黄开启态 ⇒ 必须判 on，且分数接近 1.0。"""
    ui = _ui()
    state, sc = ui.auto_battle_state(_frame("battle_ult_animation.png"))
    assert state == "on", f"应判 on，实际 {state}（分 {sc:.3f}）"
    assert sc >= 0.90, f"分数应 ≥0.90，实际 {sc:.3f}"


@pytest.mark.parametrize("name", [
    "battle_area_6_13_4k.jpg",            # 局内非战斗，背景金黄落叶
    "20261210-150926_choice_bless.jpg",   # 选祝福页
    "20261209-235936_pause.jpg",          # 暂停面板
])
def test_no_false_positive(name):
    """非战斗帧必须**不**判 on（金黄背景是最危险的假阳性来源）。"""
    ui = _ui()
    state, sc = ui.auto_battle_state(_frame(name))
    assert state == "unknown", f"{name} 误判为 {state}（分 {sc:.3f}）"


def test_speed_state_is_implemented_since_1220():
    """2026-12-20 已补二倍速判据（金星标 + 字形墨水）：终结技帧里二倍速是「灰+斜杠」= slashed。"""
    ui = _ui()
    state, sc = ui.speed_state(_frame("battle_ult_animation.png"))
    assert state == "slashed", (state, sc)


def test_rois_are_in_top_right():
    """三个按钮 ROI 必须都在右上角（x≥0.8, y≤0.15）。"""
    ui = _ui()
    for name, (x, y, w, h) in ui.BATTLE_BTN_ROIS.items():
        assert x >= 0.8, f"{name} ROI x={x} 不在右上角"
        assert y <= 0.15, f"{name} ROI y={y} 不在顶部"
        assert y + h <= 0.20, f"{name} ROI 太靠下"


def test_describe_is_log_friendly():
    ui = _ui()
    txt = ui.describe(_frame("battle_ult_animation.png"))
    assert "自动战斗=on" in txt and "二倍速=" in txt
