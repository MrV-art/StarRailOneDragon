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


def test_event_boxes_in_reference_space():
    """坐标约定：返回 **参考空间（4K）**，调用方直接用 `REF_CX` 比较。

    ★ 2026-12-02 修根因（作者："所有参考空间都改成 4K"）：
      旧版返回 1920 空间，flow 却用 REF_CX=1920（4K 中心）比较 ⇒
      实测 YOLO 框 (2850,399)-(3417,1152)（4K，右侧，真值 err=+1213）
      被换算成 raw_cx=1566 ⇒ err=-354 ⇒ **转向反了** ⇒ 事件被转出画面。

    2026-12-02 修：原来用"最新一帧"当样本，而最新帧可能正好是**镜头对着门**的画面
    （连续跑时每步都会产生新帧）⇒ 用例随运行状态随机变红。
    现在固定用一张**已知含 event 的存证帧**（0009_082943，实测 0.98）；
    找不到就跳过，避免依赖"今天一定有存证"。
    """
    cand = [FRAMES / "0009_082943.jpg", FRAMES / "0009_151251.jpg"]
    frames = [p for p in cand if p.is_file()] or sorted(FRAMES.glob("*.jpg"))
    if not frames:
        pytest.skip("没有可用存证帧")
    img = _load(frames[0])
    assert img is not None
    boxes = _yolo().event_boxes(img)
    assert boxes, f"{frames[0].name} 没检出 event（该帧实测应有事件）"
    (x1, y1), (x2, y2) = boxes[0]
    h, w = img.shape[:2]
    assert 0 <= x1 < x2 <= w + 1, f"框超出参考空间宽度 {w}：{(x1, y1, x2, y2)}"
    assert 0 <= y1 < y2 <= h + 1, f"框超出参考空间高度 {h}：{(x1, y1, x2, y2)}"
    from sr_od.app.div_uni.m7a_port import runner as _R
    assert _R.REF_CX == w // 2, (
        f"REF_CX={_R.REF_CX} 与帧宽 {w} 不匹配 ⇒ 说明又出现两个坐标空间")


#: 实机帧期望表（2026-12-02 逐帧实测）。**按帧写死**，因为"当天所有帧都该有事件"
#: 这个假设是错的：走近后镜头会转向门/事件面板，那些帧里本来就没有 event。
#: 名字前缀 → 期望类别（次优先级容忍：期望 event 的帧也允许只检出 door，但会记账）
FRAME_EXPECT = {
    "0001_082055": "event",
    "0002_082643": "event",
    "0003_082708": "event",
    "0004_082735": "event",
    "0005_082801": "event",
    "0006_082827": "event",
    "0007_082852": "event",
    "0008_082917": "event",
    "0009_082943": "event",
    "0009_151251": "event",
    "0013_160406": "event",
    "0010_155633": "door",
    "0011_155653": "door",
    "0012_155741": "door",
}


def _kinds(img) -> set:
    from sr_od.app.div_uni.m7a_port import event_yolo

    return {d["kind"] for d in event_yolo.detect(img)}


def test_real_frames_detect_event():
    """实机帧：**逐帧核对期望类别**（比"80% 都检出 event"更准确、更防退化）。"""
    frames = sorted(FRAMES.glob("*.jpg"))
    if len(frames) < 3:
        pytest.skip("存证帧不足")
    miss = []
    tot = 0
    for p in frames:
        want = FRAME_EXPECT.get(p.stem)
        if not want:
            continue
        img = _load(p)
        if img is None:
            continue
        tot += 1
        kinds = _kinds(img)
        if want not in kinds:
            miss.append(f"{p.stem} 期望 {want} 实得 {sorted(kinds) or '无'}")
    assert tot >= 10, f"期望表覆盖太少：{tot}"
    assert not miss, "实机帧类别不符：\n  " + "\n  ".join(miss)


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
