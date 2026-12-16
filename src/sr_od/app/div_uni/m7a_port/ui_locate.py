# -*- coding: utf-8 -*-
"""控件按钮定位：多判据 + 唯一性（闸门 ㉖ 要求）。作者 2026-12-13 要求：
「不允许单纯的 OCR，我的想法是加上区域大致范围、可分辨的标志、相对位置等等之类的。」

## 为什么要这个模块

实机事故（2026-12-13 18:1x，事件「猜拳游戏」）：

```
正文读完后右下按钮从「▼」变成「选择」
旧实现只认「确定」文字 + 固定坐标 ⇒ 反复点 ▼ 的位置，面板不动，空转 57 秒
```

同一天另外两处同类误判：正文里也有「如果你选择现在掀桌…」（裸 OCR 会把正文当按钮）、
「继续进度」在模式选择页与大厅各一个（裸关键词分不开）。

## 判据（任一不满足就**拒点**并给拒因）

1. **区域**（区域大致范围）：按钮只可能出现在右栏底部 `event_action_roi`；
2. **形状**（可分辨标志）：整条按钮是一个**细长边框**（宽/高 ≈ 4~8，宽度占比 ≥0.3）；
3. **图标或文字**：按钮左侧有**右箭头图标**（模板匹配），或框内文字含
   「选择/确定/继续/确认」；
4. **唯一性**：ROI 内符合条件的候选**必须恰好 1 个**（多个 ⇒ 拒点，交人工）。

## 为什么不自己做 OCR

走项目唯一 OCR 实现（`div_uni_auto.ocr_items`），并且**只在已限定的 ROI 小条里**读，
文字只是判据之一 —— 这与"裸 OCR 点击"是两件事。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from one_dragon.utils.log_utils import log

#: 事件页右侧按钮区（1920 归一化；实测「选择」按钮 x0.70~0.90 / y0.66~0.70）
EVENT_ACTION_ROI = (0.62, 0.60, 0.38, 0.16)

#: 允许的动作文字（包含匹配）
ACTION_TEXTS = ("选择", "确定", "继续", "确认")

#: 细长按钮的形状范围
SHAPE_ASPECT_MIN = 3.0
SHAPE_ASPECT_MAX = 12.0
SHAPE_W_RATIO_MIN = 0.30
SHAPE_FILL_MIN = 0.35

#: 图标模板与阈值
_TPL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..",
                        "assets", "m7a", "images", "event_ui")
ARROW_TEMPLATE = os.path.normpath(os.path.join(_TPL_DIR, "arrow_right.png"))
ARROW_MIN = 0.75


@dataclass
class LocateResult:
    ok: bool
    x: int = 0
    y: int = 0
    evidence: list[str] = field(default_factory=list)
    reject: str = ""


def _norm_frame(frame):
    """统一到 1920（模板与 ROI 都是 1920 尺度）。"""
    import cv2

    if frame is None:
        return None
    if frame.shape[1] > 2200:
        return cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)
    return frame


def _roi(frame):
    h, w = frame.shape[:2]
    x, y, rw, rh = EVENT_ACTION_ROI
    return frame[int(y * h):int((y + rh) * h), int(x * w):int((x + rw) * w)]


def _border_candidates(roi):
    """② 形状判据：Canny 找细长边框（亮色阈值法实测完全找不到 —— 边框是暗底细灰线）。"""
    import cv2

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, None, iterations=1)
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if w < 120 or h < 24:
            continue
        aspect = w / float(max(1, h))
        if not (SHAPE_ASPECT_MIN <= aspect <= SHAPE_ASPECT_MAX):
            continue
        if w / float(max(1, roi.shape[1])) < SHAPE_W_RATIO_MIN:
            continue
        fill = cv2.contourArea(c) / float(max(1, w * h))
        if fill < SHAPE_FILL_MIN:
            continue
        out.append((x, y, w, h, aspect, fill))
    return out


def _arrow_hit(roi, box) -> float:
    """③ 图标判据：按钮左侧的右箭头模板分。"""
    import cv2
    import numpy as np

    tpl = cv2.imread(ARROW_TEMPLATE) if os.path.isfile(ARROW_TEMPLATE) else None
    if tpl is None:
        return -1.0
    x, y, w, h = box[:4]
    left = roi[max(0, y):y + h, max(0, x):x + min(w, int(h * 1.6))]
    if left.shape[0] < tpl.shape[0] or left.shape[1] < tpl.shape[1]:
        return -1.0
    res = cv2.matchTemplate(left, tpl, cv2.TM_CCOEFF_NORMED)
    return float(np.nanmax(res))


def _texts_in(roi, bw):
    """③ 文字判据：ROI 内（限按钮那一行）的 OCR 文本列表（统一 normalize）。

    ★ 走**项目唯一 OCR 实现** `div_uni_auto.ocr_items`（它内部用 get_ocr()），
      不自造 OCR 通道 —— 这正是本模块想禁止的「裸 OCR」之外的正确做法：
      **区域已经限定**，文字只是判据之一，不是唯一定位手段。
    """
    from sr_od.app.div_uni.m7a_port import ocr_text

    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as _DU

        x, y, w, h, _ = bw
        pad = int(h * 0.20)
        band = roi[max(0, y - pad):y + h + pad, max(0, x):x + w]
        if band.size == 0:
            return []
        items = _DU.ocr_items(band)
    except Exception as exc:                           # noqa: BLE001
        log.debug("ROI 内 OCR 失败：%s: %s", type(exc).__name__, exc)
        return []
    return [ocr_text.normalize(t) for t, _s, _x, _y in items if t and t.strip()]


def locate_event_action(frame=None) -> LocateResult:
    """定位事件页的「选择/确定」按钮（多判据 + 唯一性）。"""
    if frame is None:
        from sr_od.app.div_uni.m7a_port import runner as _R

        frame = _R._frame_grab()
    frame = _norm_frame(frame)
    if frame is None:
        return LocateResult(False, reject="拿不到画面")
    roi = _roi(frame)
    if roi.size == 0:
        return LocateResult(False, reject="按钮区 ROI 为空")

    cands = _border_candidates(roi)
    if not cands:
        return LocateResult(False, reject="① 区域 ✓ 但没找到细长边框（形状判据失败）")

    # ② 形状过了 ⇒ ③ 图标/文字
    passed = []
    for c in cands:
        x, y, w, h, aspect, fill = c
        arrow = _arrow_hit(roi, c)
        texts = _texts_in(roi, c)
        hit_text = [t for t in texts if any(k in t for k in ACTION_TEXTS)]
        if arrow >= ARROW_MIN or hit_text:
            passed.append((c, arrow, hit_text))

    if not passed:
        return LocateResult(False, reject=f"② 有 {len(cands)} 个细长边框，但图标与文字都没命中")
    if len(passed) > 1:
        return LocateResult(False, reject=f"④ 候选不唯一（{len(passed)} 个）⇒ 拒点，交人工")

    c, arrow, hit_text = passed[0]
    x, y, w, h, aspect, fill = c
    # 点击点 = 按钮条中心（避开左侧图标，稍微偏右）
    px = int(EVENT_ACTION_ROI[0] * frame.shape[1]) + x + int(w * 0.62)
    py = int(EVENT_ACTION_ROI[1] * frame.shape[0]) + y + h // 2
    ev = [f"区域=event_action_roi", f"形状=边框{w}x{h}(占比{fill:.2f})"]
    if arrow >= ARROW_MIN:
        ev.append(f"图标=右箭头({arrow:.2f})")
    if hit_text:
        ev.append(f"文字={hit_text[0]}")
    ev.append("唯一性=1")
    return LocateResult(True, px, py, ev, "")
