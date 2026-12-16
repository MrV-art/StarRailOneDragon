"""UI 图标识别：**只吃字形形状，不吃底色/主题色**。

作者 2026-12-06 定的规矩：
    「结合它的白色图标和文字来做识别会比较稳，图案背景就不要参与识别，
      因为换主题的话颜色会变」

做法：
    1. 模板存的是**字形掩码**（自适应二值化后的黑白图），不是彩色截图；
    2. 屏幕侧同样转成字形掩码再匹配，并且**两种极性都试**（深色字/浅色字都覆盖）；
    3. 因此主题配色、选中态高亮的深浅变化都不影响识别。

坐标系：模板是按 **4K（3840x2160）** 采集的，匹配返回的也是 4K 绝对坐标（符合项目 REF 空间约定）。
"""

from __future__ import annotations

import os

import cv2
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_TMPL_DIR = os.path.join(_HERE, "ui_icons")

# 形状匹配阈值：实测正例 0.92~1.00，负例 0.43~0.62（2026-12-06，矿宇纷争/手机菜单/大世界三帧交叉验证）
DEFAULT_THRESHOLD = 0.85

_cache: dict[str, np.ndarray] = {}


def glyph_mask(bgr_or_gray: np.ndarray) -> np.ndarray:
    """把一帧/一块图转成字形掩码（与底色、主题色无关）。"""
    gray = bgr_or_gray if bgr_or_gray.ndim == 2 else cv2.cvtColor(bgr_or_gray, cv2.COLOR_BGR2GRAY)
    return cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 31, -8
    )


def _load(name: str) -> np.ndarray | None:
    if name in _cache:
        return _cache[name]
    path = os.path.join(_TMPL_DIR, name if name.endswith(".png") else name + ".png")
    if not os.path.isfile(path):
        return None
    tmpl = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if tmpl is None:
        return None
    _cache[name] = tmpl
    return tmpl


def find_icon(
    name: str,
    screen_bgr: np.ndarray | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[int, int, float] | None:
    """在整屏里找字形图标。

    Args:
        name: 模板名（`ui_icons/<name>.png`，不带扩展名也行）
        screen_bgr: 4K 截图；None 时自己截
        threshold: 匹配阈值

    Returns:
        (cx, cy, score) —— 4K 绝对坐标的中心点与得分；没找到返回 None。
    """
    tmpl = _load(name)
    if tmpl is None:
        return None
    if screen_bgr is None:
        from sr_od.app.div_uni.m7a_compat.frame_ops import screenshot  # G6-1：原 div_uni_auto

        screen_bgr = screenshot()
    if screen_bgr is None:
        return None

    screen_mask = glyph_mask(screen_bgr)
    if screen_mask.shape[0] < tmpl.shape[0] or screen_mask.shape[1] < tmpl.shape[1]:
        return None

    best_score, best_loc = -1.0, (0, 0)
    for candidate in (tmpl, 255 - tmpl):
        res = cv2.matchTemplate(screen_mask, candidate, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_score:
            best_score, best_loc = max_val, max_loc

    if best_score < threshold:
        return None
    cx = best_loc[0] + tmpl.shape[1] // 2
    cy = best_loc[1] + tmpl.shape[0] // 2
    return cx, cy, float(best_score)


def has_icon(name: str, screen_bgr: np.ndarray | None = None, threshold: float = DEFAULT_THRESHOLD) -> bool:
    return find_icon(name, screen_bgr, threshold) is not None
