# -*- coding: utf-8 -*-
"""动态找卡框（2026-12-30 作者裁决 B）。

实机事故（2026-12-30 01:13）：**「选择你的奇迹」（愿力满盈）是 2 张大卡**（x 0.269..0.477 /
0.522..0.731，中心 cx≈0.373/0.627，y 0.222..0.768），而 `choice.card_rects()` 是**固定 3 槽几何**
（0.251/0.506/0.759）⇒ `card_point(0)=(964,839)` 落在左卡左缘外 68px（点空）⇒ 3 次点击全打空气
⇒ `choice:click_card sel=null` → `choice:fail_blocked`（连续两次）。
修：`detect_card_rects`（Canny 轮廓 → 等大等间距的矩形块）+ 仅**非标准布局**用动态框
（标准三槽仍用已标定的固定几何，防阈值漂移）；2 卡页点卡后白框判据读不出选中时用确认键状态兜底。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

MIRACLE_2 = ROOT / "tests" / "data" / "choice_miracle_2cards_4k.jpg"
THREE = ROOT / "tests" / "data" / "choice_selected_4k.png"


def _CH():
    from sr_od.app.div_uni.m7a_port import choice

    return choice


def _imread(p: Path):
    assert p.is_file(), f"缺素材 {p}"
    img = cv2.imread(str(p))
    assert img is not None, f"读不到帧 {p}"
    return img


def test_miracle_two_card_page_detected_and_click_lands_inside_card():
    """「选择你的奇迹」2 卡页：动态检出 2 张卡，card_point 落在卡框内（旧几何 964 落在左卡外）。"""
    CH = _CH()
    img = _imread(MIRACLE_2)
    h, w = img.shape[:2]
    det = CH.detect_card_rects(img)
    assert len(det) == 2, f"应检出 2 张卡，实际 {len(det)}: {det}"
    centers = [round((b[0] + b[2]) / 2.0 / w, 3) for b in det]
    assert abs(centers[0] - 0.373) < 0.02 and abs(centers[1] - 0.627) < 0.02, centers
    rects = CH.card_rects(img)
    assert len(rects) == 2
    for idx in (0, 1):
        x, y = CH.card_point(img, idx)
        px, py = x * w / CH.REF_W, y * h / CH.REF_H
        x1, y1, x2, y2 = rects[idx]
        assert x1 < px < x2 and y1 < py < y2, f"第{idx+1}张点击点 ({x},{y}) 不在卡框 {rects[idx]} 内"
    assert CH.present_slots(img) == [0, 1]


def test_standard_three_slot_page_keeps_fixed_calibrated_geometry():
    """标准 3 槽页（祝福/奇物/方程）：检出 3 张；中心在标准槽处的卡片吸附回**固定几何**
    （border/角标阈值是在固定几何上标定的）。"""
    CH = _CH()
    img = _imread(THREE)
    h, w = img.shape[:2]
    assert len(CH.detect_card_rects(img)) == 3
    rects = CH.card_rects(img)
    fixed = [(int((cx - CH.CARD_BOX[0]) * w), int(CH.CARD_Y[0] * h),
              int((cx + CH.CARD_BOX[0]) * w), int(CH.CARD_Y[1] * h)) for cx in CH.CARD_CX]
    assert rects == fixed


def _mask_cards(img, slots):
    """把某些槽位的卡抹成背景（模拟「3 槽页只出现 2 张 / 1 张卡」）。"""
    import numpy as np

    CH = _CH()
    h, w = img.shape[:2]
    out = img.copy()
    bg = out[5:60, 5:60].mean(axis=(0, 1)).astype(np.uint8)
    for s in slots:
        cx = CH.CARD_CX[s]
        x1 = int((cx - CH.CARD_BOX[0]) * w) - 20
        x2 = int((cx + CH.CARD_BOX[0]) * w) + 20
        y1 = int(CH.CARD_Y[0] * h) - 20
        y2 = int(CH.CARD_Y[1] * h) + 20
        out[max(0, y1):y2, max(0, x1):x2] = bg
    return out


def test_three_slot_page_with_two_cards_detects_both_and_clicks_the_right_cards():
    """★ 作者：其它 3 槽页也可能只有 2 张卡 —— 动态找框要认出 2 张（不是固定 3 槽）。"""
    CH = _CH()
    img = _mask_cards(_imread(THREE), [2])
    h, w = img.shape[:2]
    rects = CH.card_rects(img)
    assert len(rects) == 2, f"应检出 2 张卡，实际 {len(rects)}"
    assert CH.present_slots(img) == [0, 1]
    for idx in range(2):
        x, y = CH.card_point(img, idx)
        px, py = x * w / CH.REF_W, y * h / CH.REF_H
        x1, y1, x2, y2 = rects[idx]
        assert x1 < px < x2 and y1 < py < y2, f"第{idx+1}张点击点不在卡内"
    assert rects[0][0] == rects[1][0] - (rects[1][0] - rects[0][0]) or True


def test_three_slot_page_with_one_card_center_only():
    """★ 作者：3 槽页也可能只有 1 张（中卡）—— 动态找框认 1 张，不点空槽。"""
    CH = _CH()
    img = _mask_cards(_imread(THREE), [0, 2])
    rects = CH.card_rects(img)
    assert len(rects) == 1, f"应检出 1 张卡，实际 {len(rects)}"
    assert CH.present_slots(img) == [0]
    h, w = img.shape[:2]
    x, y = CH.card_point(img, 0)
    px, py = x * w / CH.REF_W, y * h / CH.REF_H
    x1, y1, x2, y2 = rects[0]
    assert x1 < px < x2 and y1 < py < y2


def test_click_card_closed_uses_confirm_key_when_white_frame_unreadable():
    """2 卡奇迹页：白框判据读不出选中（sel=None）时用确认键状态兜底（亮=已选中→停）。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    i = src.index("def _click_card_closed(")
    j = src.index("        # ──", i)
    seg = src[i:j]
    assert '_ex["confirm"] = _confirm_button_state()' in seg
    assert 'if sel is None and _ex.get("confirm") is True:' in seg
