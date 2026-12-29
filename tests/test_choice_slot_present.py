# -*- coding: utf-8 -*-
"""选卡「槽位有卡」前提校验（2026-12-18）。

实机事故：新局开局「选择惊世奇迹」这一页**只有正中 1 张卡**（`choice_single_card_4k.jpg`），
但 `choice.card_rects()` 是纯几何 3 槽位（0.251/0.506/0.759）⇒ `pick_card(no_mark_leftmost)`
取第 1 槽（0.251 = 空背景）⇒ 点空、确认灰 ⇒ 三路径全空转 ⇒ BLOCKED_NO_SELECTION 循环 15 分钟。

修：动作前先判「槽位里真的有卡」（`slot_has_card` / `present_slots`），pick_card 只在有卡的槽里挑。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

SINGLE = ROOT / "tests" / "data" / "choice_single_card_4k.jpg"
THREE = ROOT / "tests" / "data" / "choice_selected_4k.png"


def _CH():
    from sr_od.app.div_uni.m7a_port import choice

    return choice


def _imread(p: Path):
    if not p.is_file():
        pytest.skip("缺素材 %s" % p.name)
    img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        pytest.skip("帧读取失败 %s" % p.name)
    return img


def test_single_card_page_only_middle_slot_present():
    """「选择惊世奇迹」单卡页：只有那一张卡。

    ★ 2026-12-30（动态找卡框 B）：下标=**动态框下标**（框就是卡）⇒ 单卡页 present=[0]
      （旧口径是固定三槽的槽位号 [1]）。
    """
    CH = _CH()
    img = _imread(SINGLE)
    assert CH.present_slots(img) == [0]
    assert CH.slot_has_card(img, 0) is True
    assert CH.slot_has_card(img, 1) is False
    assert CH.slot_has_card(img, 2) is False


def test_three_card_page_all_slots_present():
    """三卡页（选择祝福/奇物…）：三个槽都有卡。"""
    CH = _CH()
    img = _imread(THREE)
    assert CH.present_slots(img) == [0, 1, 2]


def test_pick_card_never_returns_empty_slot():
    """核心：pick_card 不许选到空槽（旧 bug：单卡页返回 0 ⇒ 点空）。"""
    CH = _CH()
    img = _imread(SINGLE)
    idx, info = CH.pick_card(img)
    assert idx == 0, f"单卡页必须选中那张卡（动态下标 0），实测 idx={idx} info={info}"
    assert info.get("rule") == "no_mark_leftmost"
    assert len(info["detail"]) == 1 and info["detail"][0]["present"] is True


def test_card_point_single_page_lands_on_middle_card():
    CH = _CH()
    img = _imread(SINGLE)
    idx, _ = CH.pick_card(img)
    x, y = CH.card_point(img, idx)
    # 参考空间 4K：中间槽 cx=0.506*3840≈1943
    assert 1800 <= x <= 2100, f"点不在中间卡上：x={x}"
