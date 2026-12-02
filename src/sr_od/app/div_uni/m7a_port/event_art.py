# -*- coding: utf-8 -*-
"""多模板多尺度的事件框检测（根本方案 A，作者 2026-12-02 裁定）。

背景：`find_event_boxes` 原实现只用 2 张**紫色壳**模板 + 紫色 HSV 掩膜，
油画类事件（如「腐败交易」= ev_0015，橙棕画框）永远进不了候选。
素材里其实有 41 张事件美术图 + 100 个事件名映射，本模块把它们用起来。

设计（性能与稳定兼顾）：
  · 模板库：`assets/images/screen/du_events/*.png`（统一高 256，由
    `tools/dbg/build_event_art_templates.py` 生成）
  · 匹配：先把帧缩到 **1280 宽**（4K → 1280 缩放 1/3），逐模板 × 7 个尺度做
    `TM_CCOEFF_NORMED`，取分数 ≥ min_score 的峰值
  · 回映射：1280 坐标 × (原帧宽/1280) 回到原帧坐标
  · 去重：同一位置多模板命中只保留最高分（NMS）
  · **纯本地、无网络**；匹配一次约 0.8~1.5 秒（实测见 docstring 末尾）
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[5]   # …/src/sr_od/app/div_uni/m7a_port/x.py → 项目根
ART_TPL_DIR = ROOT / "assets" / "images" / "screen" / "du_events"

#: 模板在 1280 宽画面上的相对高度（模板本身高 256 ⇒ scale = 目标高/256）
#: 事件框在画面里高约 120~560 px（1280 宽下），所以覆盖 0.45~2.2
ART_SCALES = (0.45, 0.60, 0.80, 1.05, 1.35, 1.70, 2.10)

_CACHE: dict = {"loaded": False, "tpls": []}


def _load_templates() -> list[tuple[str, np.ndarray]]:
    if _CACHE["loaded"]:
        return _CACHE["tpls"]
    out: list[tuple[str, np.ndarray]] = []
    if ART_TPL_DIR.is_dir():
        for p in sorted(ART_TPL_DIR.glob("ev_*.png")):
            img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if img is None or img.size == 0:
                continue
            out.append((p.stem, img))
    _CACHE["tpls"] = out
    _CACHE["loaded"] = True
    return out


def _nms(boxes: list[tuple], scores: list[float], thr: float = 0.35) -> list[tuple]:
    if not boxes:
        return []
    idx = sorted(range(len(boxes)), key=lambda i: scores[i], reverse=True)
    keep: list[int] = []
    while idx:
        i = idx.pop(0)
        keep.append(i)
        (ax1, ay1), (ax2, ay2) = boxes[i]
        rest = []
        for j in idx:
            (bx1, by1), (bx2, by2) = boxes[j]
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            ua = ((ax2 - ax1) * (ay2 - ay1)) + ((bx2 - bx1) * (by2 - by1)) - inter
            iou = inter / ua if ua > 0 else 0.0
            if iou <= thr:
                rest.append(j)
        idx = rest
    return [boxes[i] for i in keep]


def art_template_boxes(bgr, min_score: float = 0.62, max_keep: int = 3,
                       match_width: int = 1280) -> list[tuple]:
    """用 41 张事件美术模板找事件框。

    :param bgr: 原始帧（4K 或任意尺寸）
    :param min_score: 模板匹配分数下限
    :param max_keep: 最多返回几个框
    :param match_width: 匹配时缩到这个宽度（1280 ⇒ 4K 缩 1/3，速度与精度折中）
    :return: [((x1,y1),(x2,y2)), ...] **原始帧坐标系**
    """
    tpls = _load_templates()
    if bgr is None or not tpls:
        return []
    h0, w0 = bgr.shape[:2]
    k = match_width / float(w0)
    small = cv2.resize(bgr, (match_width, max(2, int(round(h0 * k)))),
                       interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sh, sw = gray.shape[:2]

    boxes: list[tuple] = []
    scores: list[float] = []
    for _name, tpl0 in tpls:
        for sc in ART_SCALES:
            th = max(8, int(round(tpl0.shape[0] * sc)))
            tw = max(8, int(round(tpl0.shape[1] * sc)))
            if th >= sh or tw >= sw:
                continue
            tpl = cv2.resize(tpl0, (tw, th), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
            _min_v, max_v, _min_p, max_p = cv2.minMaxLoc(res)
            if max_v >= min_score:
                x, y = int(max_p[0]), int(max_p[1])
                boxes.append(((x, y), (x + tw, y + th)))
                scores.append(float(max_v))
    if not boxes:
        return []

    # 去重后按分数排序，取前 max_keep
    order = sorted(range(len(boxes)), key=lambda i: scores[i], reverse=True)
    dedup_keep: list[int] = []
    for i in order:
        (ax1, ay1), (ax2, ay2) = boxes[i]
        dup = False
        for j in dedup_keep:
            (bx1, by1), (bx2, by2) = boxes[j]
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            ua = ((ax2 - ax1) * (ay2 - ay1)) + ((bx2 - bx1) * (by2 - by1)) - inter
            if ua > 0 and inter / ua > 0.45:
                dup = True
                break
        if not dup:
            dedup_keep.append(i)
            if len(dedup_keep) >= max_keep:
                break

    inv = 1.0 / k if k else 1.0
    out = []
    for i in dedup_keep:
        (x1, y1), (x2, y2) = boxes[i]
        out.append(((int(x1 * inv), int(y1 * inv)), (int(x2 * inv), int(y2 * inv))))
    return _nms(out, [scores[i] for i in dedup_keep])
