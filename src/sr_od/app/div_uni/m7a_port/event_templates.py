# -*- coding: utf-8 -*-
"""**事件模板检测**（作者 2026-11-30：拍了两张事件素材，做多尺度模板匹配）

为什么加：事件原来只有 YOLO（概率性）—— 同一帧有时检出、有时 0 个，
`_rotate_feature_to_center` 拿到抖动的 getter 就会"居中 2 轮丢框 ⇒ 转开镜头"。
门的模板匹配是确定性的、每帧都给框，所以门居中能收敛。这里给事件补上同类能力。

用法（由 `runner._interact_candidates(use_templates=True)` 调用，**保持单一入口**）：
    本模块只提供"给定帧 → 事件框列表（1920 空间）"，不自己调检测/不走流程。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
TPL_DIR = ROOT / "assets" / "images" / "screen" / "divergent_universe"

#: 事件模板（原生 4K 裁切）。目前只有两档：中近(608×828) / 近(336×456)
def template_paths() -> list[Path]:
    return sorted(TPL_DIR.glob("event_4k_*.png"))


_TPL_CACHE: dict[str, object] = {}

#: 尺度扫描范围（相对模板原始尺寸）。4K 帧上事件从 ~110px 到 ~900px 高都可能出现
SCALES = (0.16, 0.20, 0.24, 0.29, 0.34, 0.40, 0.47, 0.55, 0.64, 0.74,
          0.85, 0.97, 1.10, 1.25)


def find_event_boxes(bgr, min_score: float = 0.62, max_hits: int = 3) -> list[tuple]:
    """返回事件框列表 ``[((x1,y1),(x2,y2)), ...]``，坐标是 **1920 归一化空间**。

    两段式（照抄门那套性能做法）：
      ① 粗搜：把帧和模板都缩到 1/4，扫所有尺度，取分数最高的一批位置；
      ② 精修：只在命中 ROI 上用原分辨率试 ±0.03/±0.06 五个尺度，取最高分。
    """
    import cv2
    import numpy as np

    if bgr is None:
        return []
    paths = template_paths()
    if not paths:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    H, W = gray.shape[:2]
    q = 4
    small = cv2.resize(gray, (W // q, H // q), interpolation=cv2.INTER_AREA)
    coarse: list[tuple[float, Path, float, tuple[int, int], object]] = []
    for p in paths:
        key = str(p)
        tg = _TPL_CACHE.get(key)
        if tg is None:
            img = cv2.imread(key, cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            _TPL_CACHE[key] = img
            tg = img
        for s in SCALES:
            w = int(tg.shape[1] * s / q)
            h = int(tg.shape[0] * s / q)
            if w < 24 or h < 24 or w >= small.shape[1] or h >= small.shape[0]:
                continue
            tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(small, tt, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            coarse.append((float(mx), p, s, loc, tg))
    if not coarse:
        return []
    coarse.sort(key=lambda t: -t[0])
    hits: list[tuple] = []
    used: list[tuple[int, int]] = []
    for score0, p, s0, loc, tg in coarse:
        if len(hits) >= max_hits:
            break
        cx, cy = loc[0] * q, loc[1] * q
        if any(abs(cx - ux) < 120 and abs(cy - uy) < 120 for ux, uy in used):
            continue
        pad = max(80, int(tg.shape[1] * s0 * 0.30))
        x0, y0 = max(0, cx - pad), max(0, cy - pad)
        x1 = min(W, cx + int(tg.shape[1] * s0) + pad)
        y1 = min(H, cy + int(tg.shape[0] * s0) + pad)
        roi = gray[y0:y1, x0:x1]
        best = (0.0, None)
        for k in (-0.06, -0.03, 0.0, 0.03, 0.06):
            s = s0 + k
            if s <= 0.1:
                continue
            w, h = int(tg.shape[1] * s), int(tg.shape[0] * s)
            if w < 40 or h < 40 or w >= roi.shape[1] or h >= roi.shape[0]:
                continue
            tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(roi, tt, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc2 = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), (x0 + loc2[0], y0 + loc2[1], w, h))
        if best[1] is None or best[0] < min_score:
            continue
        x, y, w, h = best[1]
        used.append((cx, cy))
        k = W / 1920.0                       # 4K → 1920 归一化
        hits.append((((x / k), (y / k)), ((x + w) / k, (y + h) / k)))
        del np
    return hits
