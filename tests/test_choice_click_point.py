# -*- coding: utf-8 -*-
"""选卡：点击点必须在图案区 + 验证必须走语义（作者 2026-12-10 A+C 裁决）。

背景（实机 23:16）：
    点卡中心 y=0.52（描述文字区）⇒ 三张卡仍全灰、「确认」保持禁用 ⇒ 两次「选卡无效果」。
    点图案区 y≈0.30 ⇒ 立刻亮边并解锁「确认」。
    边框亮度判据不可跨屏：未选中帧 0.75 / 另一屏 0.00（2026-11-29 标定是 1600×900）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SELECTED_FRAME = _HERE / "data" / "choice_selected_4k.png"


def _cv2():
    return pytest.importorskip("cv2")


def _CH():
    from sr_od.app.div_uni.m7a_port import choice

    return choice


def test_card_img_y_is_in_picture_area():
    """图案区常量必须落在卡框上部（0.20~0.40），绝不能回到描述区 0.5+。"""
    CH = _CH()
    assert 0.20 <= CH.CARD_IMG_Y <= 0.40, f"CARD_IMG_Y={CH.CARD_IMG_Y} 不在图案区"


def test_card_point_uses_img_y_not_center():
    """card_point 的 y 必须落在卡框图案区高度（而不是 0.52 那种中心点）。"""
    cv2 = _cv2()
    CH = _CH()
    if not SELECTED_FRAME.is_file():
        pytest.skip("缺选择页帧")
    img = cv2.imread(str(SELECTED_FRAME))
    assert img is not None
    rects = CH.card_rects(img)
    assert len(rects) == 3, f"应检出 3 张卡，实际 {len(rects)}"
    for idx in range(3):
        x, y = CH.card_point(img, idx)
        x1, y1, x2, y2 = rects[idx]
        rel = (y - y1) / max(1.0, (y2 - y1))
        assert 0.2 <= rel <= 0.45, f"第{idx+1}张点卡 y 相对位置 {rel:.2f} 不在图案区"
        assert x1 <= x <= x2, f"第{idx+1}张点卡 x={x} 超出卡框"


def test_verification_is_semantic_not_brightness():
    """pick_choice 必须用「界面是否离开 choice」验证，并且不许拿 selected_index 阻断。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    start = src.index('if kind == "pick_choice":')
    end = src.index('if kind == "pick_station":')
    block = src[start:end]
    assert "BLOCKED_NO_SELECTION" in block, "必须在两次失效后明确报阻塞"
    assert "st != \"choice\"" in block, "验证必须是「界面是否离开 choice」"
    # selected_index 只能记日志，不许当阻断条件
    for line in block.splitlines():
        code = line.split("#", 1)[0]
        if "selected_index" in code:
            assert "log." in code, f"selected_index 只许记日志：{line.strip()}"
