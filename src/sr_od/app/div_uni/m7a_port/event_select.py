# -*- coding: utf-8 -*-
"""事件选项的**选中态**判定（作者 2026-12-14 待办："事件选项选中态模板"）。

为什么需要
----------
选完选项后，"到底选中了没有" 以前只能靠「确定」这两个字出现在 OCR 里
（`_event_confirm_visible()`）。这条判据有两个坑：
    ① 某些界面本来就有「确定」二字（面板底部/说明文字里），会假阳性；
    ② OCR 抖动时又读不到 ⇒ 假阴性 ⇒ 反复重点。

实机证据（`tests/data/event_option_selected.png`，2026-12-13 19:43 真机帧）
--------------------------------------------------------------------------
    选项 1（**已选中**）：矩形带**亮描边**，内部右侧有一个**白色药丸按钮「确定」**
    选项 2（未选中）：没有任何描边，也没有白色药丸

    白色药丸实测：ROI 内 (454,204,196,48)，填充率 **0.92**
    ⇒ 归一化中心 (0.888, 0.491)，尺寸 196x48

所以选中态用一个**形状 + 位置**判据（不是裸 OCR）：
    在右侧面板 ROI 里找「近白、宽 120~400、高 25~90、填充 ≥0.8」的圆角矩形。
    找到 ⇒ 该 y 区间所属的选项就是**当前选中项**。

本模块只读帧，不发任何输入。
"""
from __future__ import annotations

#: 右侧选项面板 ROI（x, y, w, h）——与 `_event_options_right()` 的 rx≥0.62 / 0.28≤ry≤0.86 对齐
# ★ 2026-12-17（「一抹色彩」事件）：这个事件的「确定」药丸在**选中行内右下**、实测 y=0.707
#   （旧 ROI 到 0.68 就停 ⇒ 找不到）；ROI 的 y 放到底，容差也放宽一点。
OPTION_PANEL_ROI = (0.60, 0.28, 0.37, 0.50)

#: 白色药丸（「确定」按钮）的形状阈值 —— 实测 196x48、填充 0.92
# ★ 2026-12-17 实机（冥界航行）：药丸 392x95（旧 fixture 196x48）⇒ 旧高上限 90 把大版拒了
PILL_W_RANGE = (120, 460)
PILL_H_RANGE = (25, 120)
PILL_MIN_FILL = 0.80
PILL_MIN_VALUE = 200

#: 选项的 y 归属容差（选项簇上下扩展，避免落在两簇缝里）
OPTION_Y_TOL = 0.13


def _roi(frame, roi):
    h, w = frame.shape[:2]
    x, y, rw, rh = roi
    return frame[int(y * h):int((y + rh) * h), int(x * w):int((x + rw) * w)]


def find_confirm_pill(frame) -> tuple[tuple[float, float, int, int], float] | None:
    """在右侧面板里找白色药丸按钮。返回 ``((x,y,w,h 归一化), fill)`` 或 None。"""
    import cv2

    if frame is None:
        return None
    h, w = frame.shape[:2]
    roi = _roi(frame, OPTION_PANEL_ROI)
    if roi.size == 0:
        return None
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gray, PILL_MIN_VALUE, 255, cv2.THRESH_BINARY)
    cnts, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in cnts:
        x, y, ww, hh = cv2.boundingRect(c)
        if not (PILL_W_RANGE[0] <= ww <= PILL_W_RANGE[1]):
            continue
        if not (PILL_H_RANGE[0] <= hh <= PILL_H_RANGE[1]):
            continue
        fill = cv2.contourArea(c) / float(ww * hh or 1)
        if fill < PILL_MIN_FILL:
            continue
        if best is None or fill > best[1]:
            best = ((x, y, ww, hh), float(fill))
    if best is None:
        return None
    (x, y, ww, hh), fill = best
    # ★ 归一化必须用 **ROI 自身尺寸**（不是整帧尺寸）—— 否则坐标会缩到面板左边 1/3 处
    roi_h, roi_w = roi.shape[:2]
    rx = OPTION_PANEL_ROI[0] + OPTION_PANEL_ROI[2] * (x + ww / 2.0) / float(roi_w)
    ry = OPTION_PANEL_ROI[1] + OPTION_PANEL_ROI[3] * (y + hh / 2.0) / float(roi_h)
    return (rx, ry, ww, hh), fill


def selected_index(frame, options) -> int:
    """返回**当前选中项**在 ``options``（[(rx, ry, text), ...] 按 y 排序）里的下标。

    ``-1`` = 没找到选中态（没有白色药丸 / 药丸不落在任何选项的 y 区间）。
    """
    hit = find_confirm_pill(frame)
    if hit is None or not options:
        return -1
    (_rx, ry, _w, _h), _fill = hit
    best_i, best_d = -1, 1e9
    for i, opt in enumerate(options):
        oy = opt[1] if isinstance(opt, (tuple, list)) else 0.0
        d = abs(oy - ry)
        if d <= OPTION_Y_TOL and d < best_d:
            best_i, best_d = i, d
    return best_i


def describe(frame, options) -> str:
    """一行可读结论（进日志用）。"""
    hit = find_confirm_pill(frame)
    if hit is None:
        return "选中态：无白色药丸（未选中 / 或不是选项页）"
    (_rx, ry, ww, hh), fill = hit
    idx = selected_index(frame, options)
    tail = ("第 %d 项" % (idx + 1)) if idx >= 0 else "不落在任何选项簇里"
    return "选中态：白色确定药丸 @(%.3f, %.3f) %dx%d fill=%.2f ⇒ %s" % (
        _rx / 1.0, ry, ww, hh, fill, tail)
