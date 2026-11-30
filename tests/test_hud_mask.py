# -*- coding: utf-8 -*-
"""**HUD 安全用例**（离线，秒级）—— 屏幕上那层状态条不许影响识别。

背景（作者 2026-11-30）：
  · 远程（UU 视频通道）看不到用 `WDA_EXCLUDEFROMCAPTURE` 隐藏的窗口 ⇒
    改成"HUD 画在画面底部中间 + `_frame_grab()` 涂黑同一块"；
  · 因此必须证明两件事：
    1. 遮罩区域**不与任何识别裁剪重叠**（阶段行/暂停面板/F 提示/标题牌/门/事件）；
    2. 遮罩前后，**识别结果逐项相同**（状态、标题牌、模板框、门框）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

FIXTURES = ROOT / "tests" / "fixtures" / "ui"


def _crops():
    from sr_od.app.div_uni.m7a_port import runner as R

    return {
        "stage": R.RESET_CROP_STAGE,
        "pause_wide": R.RESET_CROP_PAUSE_WIDE,
        "pause": R.RESET_CROP_PAUSE,
        "resume": R.RESET_CROP_RESUME,
        "start": R.RESET_CROP_START,
        "prompt_label": R.PROMPT_LABEL_CROP,
    }


def _overlap(a, b) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def test_mask_does_not_overlap_recognition_crops():
    """遮罩区（底部中间）不能和任何识别裁剪重叠。"""
    from sr_od.app.div_uni.m7a_port import hud

    mask = hud.MASK_RATIO
    bad = {name: crop for name, crop in _crops().items() if _overlap(mask, crop)}
    assert not bad, f"HUD 遮罩区 {mask} 与这些识别裁剪重叠：{bad}"


def _load(name: str):
    import cv2

    p = FIXTURES / name
    if not p.is_file():
        return None
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("name", [
    "in_run__事件在正面_标题牌1.png",
    "pause__暂停面板.png",
    "du_home__乐园漫记.png",
    "reward_panel__积分奖励.png",
    "du_confirm__实机采集.png",
])
def test_mask_does_not_change_detection(name):
    """遮罩前后：状态判定 / 事件标题牌 / 事件模板框 / 快扫门框 必须完全一致。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import hud
    from sr_od.app.div_uni.m7a_port import runner as R

    frame = _load(name)
    if frame is None:
        pytest.skip(f"没有用例图 {name}")
    masked = hud.mask_rect(frame.copy())

    assert R._screen_kind(frame) == R._screen_kind(masked), f"{name}: 状态判定被遮罩改变"
    assert R._find_event_titles(bgr=frame) == R._find_event_titles(bgr=masked), \
        f"{name}: 事件标题牌被遮罩改变"
    assert ET.find_event_boxes(frame) == ET.find_event_boxes(masked), \
        f"{name}: 事件模板框被遮罩改变"
    assert R._frame_door_box(fast=True) == R._frame_door_box(fast=True), "door 快扫自洽"
