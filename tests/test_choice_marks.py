# -*- coding: utf-8 -*-
"""选择页识别回归：绿标 / 卡片位置 / 选中态（真帧）。

fixture: tools/dbg/fixtures/vision/choice/blessing_green_mark.png
    1600x900 实机截图（2026-11-29），特征：
      · 第 1 张卡右上角有**绿色圆标**（作者指出）
      · 第 1 张卡**已选中**（边框亮），第 2/3 张未选中
      · 标题「选择祝福」

断言（任一条退步就红）：
1. 绿标只在第 1 张卡命中（≥0.05），第 2/3 张 ≈0
2. 黄标三张都是 0（不能把卡面米黄插画误判成"图鉴未收集"黄标）
3. pick_card 选第 1 张，规则 = green_mark
4. selected_index() == 0（边框亮的是第 1 张）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

FX = ROOT / "tools" / "dbg" / "fixtures" / "vision" / "choice" / "blessing_green_mark.png"


def _load():
    if not FX.is_file():
        return None
    return cv2.imdecode(np.frombuffer(FX.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def test_choice_marks_regression() -> None:
    from sr_od.app.div_uni.m7a_port import choice as CH

    img = _load()
    assert img is not None, f"缺少 fixture: {FX}"

    rects = CH.card_rects(img)
    assert len(rects) == 3

    greens = [CH.green_ratio(img, r) for r in rects]
    yellows = [CH.mark_ratio(img, r) for r in rects]

    assert greens[0] >= CH.GREEN_MIN_RATIO, f"第1张绿标未命中: {greens}"
    assert greens[1] < CH.GREEN_MIN_RATIO and greens[2] < CH.GREEN_MIN_RATIO, f"绿标误报: {greens}"
    assert max(yellows) < CH.MARK_MIN_RATIO, f"黄标误报（卡面插画被当成角标）: {yellows}"

    idx, info = CH.pick_card(img)
    assert idx == 0, f"应选第1张，实际 {idx + 1}（rule={info['rule']}）"
    assert info["rule"] == "green_mark", f"规则应为 green_mark，实际 {info['rule']}"

    sel = CH.selected_index(img)
    assert sel == 0, f"选中态应为第1张，实际 {sel}"
