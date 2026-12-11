# -*- coding: utf-8 -*-
"""回归：战斗 HUD 锚点在右下角（作者 2026-12-11 A）。

实测两帧「我方行动中」位置只差 1px：
    终结技帧              x=1776 y=997 → (0.925, 0.923)
    divuni_guided/041129  x=1777 y=995 → (0.926, 0.921)
反例：选祝福页卡面描述「我方目标每消耗1个战技点…」在 (0.55, 0.55) —— 屏幕中部。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

ULT_FRAME = _HERE / "data" / "battle_ult_animation.png"
GUIDED = Path(r"D:\_GAME_miHoYoAutomation\debug_shots\divuni_guided\041129_2942.png")
CHOICE_FRAME = _HERE / "data" / "20261210-150926_choice_bless.jpg"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_anchor_box_is_bottom_right():
    R = _R()
    x1, y1, x2, y2 = R.BATTLE_HUD_ANCHOR
    assert (x1, y1) >= (0.8, 0.8), f"锚点必须落在右下角，实际 {R.BATTLE_HUD_ANCHOR}"
    assert x2 == 1.0 and y2 == 1.0


def test_skill_box_excludes_mid_screen():
    R = _R()
    x1, y1, _x2, _y2 = R.BATTLE_HUD_SKILL
    assert x1 >= 0.5 and y1 >= 0.75, "战技点区必须排除屏幕中部（卡面描述在 y≈0.55）"


def test_veto_ui_list():
    R = _R()
    for st in ("choice", "pause", "popup_close", "station"):
        assert st in R.BATTLE_VETO_UI, f"{st} 必须在否决集合"


def _hud_text(frame: Path) -> tuple[str, str]:
    """返回 (锚点区文字, 技能栏区文字)。"""
    cv2 = pytest.importorskip("cv2")
    R = _R()
    img = cv2.imread(str(frame))
    assert img is not None, f"读不出 {frame}"
    if img.shape[1] > 2200:
        img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
    items = R._ocr_frame_norm(img)
    h, w = img.shape[:2]

    def collect(box):
        x1, y1, x2, y2 = box
        return "|".join(t for (t, x, y) in items
                        if x1 <= (x or 0) <= x2 and y1 <= (y or 0) <= y2)

    return collect(R.BATTLE_HUD_ANCHOR), collect(R.BATTLE_HUD_SKILL)


@pytest.mark.parametrize("frame", [ULT_FRAME, GUIDED], ids=["终结技帧", "录制041129"])
def test_real_battle_frames_hit_anchor(frame):
    if not frame.is_file():
        pytest.skip(f"缺帧 {frame}")
    anchor, _skill = _hud_text(frame)
    assert ("我方行动中" in anchor) or ("敌方行动中" in anchor), f"锚点区应读到行动中：{anchor!r}"


def test_choice_frame_does_not_hit_skill_box():
    """选祝福页的战技点/回合在屏幕中部，**不得**落进技能栏区（否则又误判）。"""
    if not CHOICE_FRAME.is_file():
        pytest.skip("缺选祝福帧")
    _anchor, skill = _hud_text(CHOICE_FRAME)
    assert "战技点" not in skill, f"技能栏区不该出现战技点：{skill!r}"
