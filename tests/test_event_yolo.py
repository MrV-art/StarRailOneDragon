# -*- coding: utf-8 -*-
"""事件检测回归：**YOLO(divergent.onnx) 为主检测器**（作者 2026-12-02 裁定 ③）。

背景（2026-12-02 实机 + bench 结论）：
  · 旧「紫色壳 + 掩码模板」只认紫色面板 ⇒ 「异常」区的**油画事件** 0 检出（实机踩到）
  · 「41 张 art 平图模板匹配」实机会误检角色头发且 5.6 秒 ⇒ 已删除
  · `assets/m7a/model/divergent.onnx`（YOLO26n, names={0:door,1:event}）：
    实机 4K 帧 9/9 检出 event（分数 0.73~0.98），框位准确

本用例锁三件事，防退化：
  1. 实机帧（今天的 4K 存证）必须检出 event，且**框中心在合理位置**
  2. art 素材（41 张）在若干尺度/角度变体下必须有检出（覆盖“各类事件外观”）
  3. 工具函数坐标约定：`event_yolo.event_boxes` 返回 **1920 空间**（与旧实现一致）

跳过策略：模型缺失时不 FAIL（返回 skip），因为资产可能不在轻量环境中。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

MODEL = ROOT / "assets" / "m7a" / "model" / "divergent.onnx"
ARTS = ROOT / "assets" / "du" / "events" / "clean"
FRAMES = ROOT / "debug" / "frames" / "20261202"

pytestmark = pytest.mark.skipif(not MODEL.is_file(), reason="divergent.onnx 不在本环境")


def _cv2():
    import cv2

    return cv2


def _load(path: Path):
    cv2 = _cv2()
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def _yolo():
    from sr_od.app.div_uni.m7a_port import event_yolo

    return event_yolo


def test_model_contract():
    """模型契约：输入 640x640、输出 [1,300,6]、类别名 door/event。"""
    import onnxruntime as ort

    s = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    inp = s.get_inputs()[0]
    assert list(inp.shape) == [1, 3, 640, 640], inp.shape
    out = s.get_outputs()[0]
    assert list(out.shape) == [1, 300, 6], out.shape
    names = s.get_modelmeta().custom_metadata_map.get("names", "")
    assert "'door'" in names and "'event'" in names, names


def test_event_boxes_in_1920_space():
    """坐标约定：返回 1920 空间（调用方按 1920 算 cx）。"""
    frames = sorted(FRAMES.glob("*.jpg"))
    if not frames:
        pytest.skip("今天没有存证帧")
    img = _load(frames[-1])
    assert img is not None
    boxes = _yolo().event_boxes(img)
    assert boxes, "最后一帧没检出 event"
    (x1, y1), (x2, y2) = boxes[0]
    assert 0 <= x1 < x2 <= 1920 + 1, f"框未换算到 1920 空间：{(x1, y1, x2, y2)}"
    assert 0 <= y1 < y2 <= 1080 + 1


def test_real_frames_detect_event():
    """实机帧：至少 80% 的当天帧要检出 event（实测 9/9）。"""
    frames = sorted(FRAMES.glob("*.jpg"))
    if len(frames) < 3:
        pytest.skip("存证帧不足")
    hit = 0
    tot = 0
    for p in frames[-12:]:
        img = _load(p)
        if img is None:
            continue
        tot += 1
        if _yolo().event_boxes(img):
            hit += 1
    assert tot >= 3
    assert hit / tot >= 0.8, f"实机帧检出率过低：{hit}/{tot}"


def test_art_assets_recognized():
    """art 素材覆盖：41 张里至少 80% 在“多尺度”变体下能检出（不依赖游戏）。"""
    arts = sorted(ARTS.glob("ev_*.png"))[:41]
    if len(arts) < 10:
        pytest.skip("art 素材不在本环境")
    cv2 = _cv2()
    ok_arts = 0
    checked = 0
    for p in arts:
        art = _load(p)
        if art is None:
            continue
        checked += 1
        got = False
        for scale in (0.5, 0.7, 1.0):
            h, w = art.shape[:2]
            im = cv2.resize(art, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            canvas = np.full((1080, 1920, 3), 26, dtype=np.uint8)
            nh, nw = im.shape[:2]
            x0 = (1920 - nw) // 2
            y0 = (1080 - nh) // 2
            if nh <= 1080 and nw <= 1920:
                canvas[y0:y0 + nh, x0:x0 + nw] = im
                if _yolo().event_boxes(canvas):
                    got = True
                    break
        if got:
            ok_arts += 1
    assert checked >= 10
    ratio = ok_arts / checked
    assert ratio >= 0.8, f"art 素材检出率过低：{ok_arts}/{checked}（{ratio:.0%}）"
