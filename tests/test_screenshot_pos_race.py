# -*- coding: utf-8 -*-
"""★ 2026-12-17「坐标偏移丢失」竞态回归（实机 22:14 (211,312) / 23:55 (151,201)）。

根因：`ensure_ready()` 的轮询（主线程）每 ~0.6s 调 `_screen_kind()`（bgr=None）→ 走到
`_enemy_info_open()` → `auto.take_screenshot()`（整帧，无 crop）⇒ 把**共享单例 auto** 的
`screenshot_pos` 重置成 (0,0)。入口线程正卡在 `find_element(..., crop=...)` 的 OCR 半秒里，
回来 `calculate_text_position()` 读到的 offset 就是 0 ⇒ 返回 crop 内相对坐标：
    22:14: (211,312) = (364,474) − (153,162)   divergent crop 原点
    23:55: (151,201) = (1341,795) − (1190,594)  guide crop 原点
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_ocr_offset_survives_another_screenshot_mid_ocr():
    from PIL import Image

    from sr_od.app.div_uni.m7a_compat.automation import Automation

    a = Automation()
    a.screenshot = Image.new("RGB", (400, 300))
    a.screenshot_pos = (1190, 594, 1920, 1080)        # guide 的 crop 原点
    a.screenshot_scale_factor = 1.0

    box = [[151, 201], [211, 201], [211, 230], [151, 230]]

    class _Ocr:
        def recognize(self, _img):
            # 模拟：OCR 这半秒里，主线程 _screen_kind() → 整帧 take_screenshot
            a.screenshot_pos = (0, 0, 1920, 1080)
            return [(box, ("指南", 0.99))]

    a._ocr = _Ocr()
    a.perform_ocr()
    tl, br = a.calculate_text_position(box, False)
    assert tl == (1341, 795), tl
    assert br == (1401, 824), br


def test_calculate_uses_ocr_snapshot_not_current_pos():
    from PIL import Image

    from sr_od.app.div_uni.m7a_compat.automation import Automation

    a = Automation()
    a.screenshot = Image.new("RGB", (10, 10))
    a.screenshot_pos = (100, 50, 1920, 1080)
    a.screenshot_scale_factor = 1.0

    class _Ocr:
        def recognize(self, _img):
            return []

    a._ocr = _Ocr()
    a.perform_ocr()
    a.screenshot_pos = (0, 0, 1920, 1080)          # 事后被改
    box = [[10, 20], [30, 20], [30, 40], [10, 40]]
    tl, br = a.calculate_text_position(box, False)
    assert tl == (110, 70), tl        # 用 OCR 时的 (100,50)，不是现在的 (0,0)
    assert a.calculate_text_position(box, True) == ((10, 20), (30, 40))


def test_screen_kind_no_longer_calls_enemy_info_open():
    """源码守卫：`_screen_kind` 里不许再调 `_enemy_info_open()`（它就是竞态的源头）。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _screen_kind(bgr=None)")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    for ln in body.splitlines():
        code = ln.split("#", 1)[0]
        assert "_enemy_info_open()" not in code, "_screen_kind 又调 auto 了（会和入口线程抢 screenshot_pos）"
        assert "auto.take_screenshot" not in code, "_screen_kind 里不许再碰 auto.take_screenshot"
