# -*- coding: utf-8 -*-
"""回归：指南页顶部「星球」页签必须靠**图像识别**定位（2026-12-10 实机要求）。

用真机 4K 帧（tests/data/guide_page_4k.jpg，指南页、第 3 个页签=星球）。
断言：
1. ``find_icon("planet_void")`` 命中，且与实测中心 (1153,407) 的偏差 < 25px；
2. 得分 ≥ DEFAULT_THRESHOLD（0.85），且**第二峰**明显更低（无歧义）；
3. ``GUIDE_PLANET_STD`` 与 4K 实测一致（换算后偏差 < 6px）——防止有人随手改回旧值。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

FRAME = _HERE / "data" / "guide_page_4k.jpg"
CX, CY = 1153, 407          # 2026-12-10 实机实测（4K 绝对坐标）


def _cv2():
    return pytest.importorskip("cv2")


def _icons():
    from sr_od.app.div_uni.m7a_port import ui_icons

    return ui_icons


def test_planet_icon_found_at_measured_center():
    cv2 = _cv2()
    if not FRAME.is_file():
        pytest.skip(f"缺测试帧：{FRAME}")
    img = cv2.imread(str(FRAME))
    assert img is not None, "测试帧读不出来"
    hit = _icons().find_icon("planet_void", screen_bgr=img)
    assert hit is not None, "星球页签没识别到（模板尺度/内容可能又对不上）"
    x, y, score = hit
    assert abs(x - CX) < 25 and abs(y - CY) < 25, f"位置偏差过大：({x},{y}) vs 实测 ({CX},{CY})"
    assert score >= _icons().DEFAULT_THRESHOLD, f"得分过低：{score:.3f}"


def test_planet_icon_is_unambiguous():
    """第二峰必须明显低于命中峰（防止命中一堆相似图标）。"""
    cv2 = _cv2()
    np = pytest.importorskip("numpy")
    icons = _icons()
    if not FRAME.is_file():
        pytest.skip(f"缺测试帧：{FRAME}")
    img = cv2.imread(str(FRAME))
    tmpl = icons._load("planet_void")
    assert tmpl is not None
    smask = icons.glyph_mask(img)
    res = np.nan_to_num(
        cv2.matchTemplate(smask, tmpl, cv2.TM_CCOEFF_NORMED), nan=0.0, posinf=0.0, neginf=0.0)
    _, score1, _, loc1 = cv2.minMaxLoc(res)
    x1, y1 = loc1[0] + tmpl.shape[1] // 2, loc1[1] + tmpl.shape[0] // 2
    assert abs(x1 - CX) < 25 and abs(y1 - CY) < 25
    cv2.circle(res, loc1, 60, 0.0, -1)                 # 抑制第一峰后看第二峰
    _, score2, _, _ = cv2.minMaxLoc(res)
    assert score1 - score2 > 0.10, f"歧义过大：第一峰 {score1:.3f} / 第二峰 {score2:.3f}"


def test_fallback_coordinate_matches_measurement():
    """兜底坐标必须和实测一致（4K = 标准×2）。"""
    from sr_od.app.div_uni.m7a_port import entry as E

    sx, sy = E.GUIDE_PLANET_STD
    assert abs(sx * 2 - CX) < 6, f"GUIDE_PLANET_STD.x={sx} 换算 4K 与实测 {CX} 不符"
    assert abs(sy * 2 - CY) < 6, f"GUIDE_PLANET_STD.y={sy} 换算 4K 与实测 {CY} 不符"
