# -*- coding: utf-8 -*-
"""**事件检测调用点回归集**（作者要求：改事件识别必须全绿）。

与 `test_event_verifier_regression.py` 的区别：
  · 那个测的是**校验函数本身**（verify_event_crop）
  · 这个测的是**调用点**：真实帧喂给 `find_event_boxes`，看它到底有没有把假货滤掉

真实帧都来自 debug/shots 里已经落盘的实机截图，逐帧写明"应当检出几个"。
新增真帧时：先人工确认，再把它加进 CASES。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
SHOTS = ROOT / "debug" / "shots"

#: (文件名, 期望检出数下限, 期望检出数上限, 说明)
CASES = [
    # 2026-12-02 修正（有画框证据）：这张图里事件「一抹色彩」**清晰可见**
    # （紫色画框 200x327，只左下角被角色压了一点）。旧断言「必须 0 个」是紫色壳时代
    # 的保守期望，早已与事实不符；YOLO 检出 score 0.62、框位准确 ⇒ 改为必须 ≥1。
    # 证据图：debug/shots/_chk__ev_diag.png（绿框套住整个画框）
    ("_ev_diag.png", 1, 1,
     "事件「一抹色彩」清晰可见（只左下角被角色压住）⇒ 必须恰好 1 个"),
    ("_all_boxes.png", 1, 1,
     "真事件清晰可见（紫框 148x269）⇒ 必须恰好 1 个"),
    ("_after_login_entry.png", 1, 2,
     "刚进局内，事件在右侧 ⇒ 1~2 个都合理"),
]


def _load(name: str):
    p = SHOTS / name
    if not p.is_file():
        return None
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("name,lo,hi,why", CASES)
def test_find_event_boxes_on_real_frame(name, lo, hi, why):
    img = _load(name)
    if img is None:
        pytest.skip(f"没有 {name}（截图被清理了？）")
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    boxes = ET.find_event_boxes(img)
    assert lo <= len(boxes) <= hi, (
        f"{name}：检出 {len(boxes)} 个，期望 {lo}~{hi} 个。{why}")


def test_fake_candidate_is_filtered_at_detection_layer():
    """灯泡（灰度、S≈35）必须**在检测层**就被滤掉，不能流到 flow。"""
    img = _load("_ev_diag.png")
    if img is None:
        pytest.skip("没有 _ev_diag.png")
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    boxes = ET.find_event_boxes(img)
    for b in boxes:
        k = ET._frame_scale(img.shape[1])
        crop = img[int(b[0][1] * k):int(b[1][1] * k),
                   int(b[0][0] * k):int(b[1][0] * k)]
        if crop.size == 0:
            continue
        ok, s_mean, _cf = ET.verify_event_crop(crop)
        assert ok, f"检出框没过颜色校验：S={s_mean:.1f}（{b}）"
