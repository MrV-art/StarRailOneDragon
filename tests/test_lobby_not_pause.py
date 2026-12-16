# -*- coding: utf-8 -*-
"""大厅（周期演算卡）不该被判成 pause —— 实机 2026-12-16 14:36 撞到的分类 bug。

现象：差分宇宙大厅的周期演算页（探索进度 9/13，按钮「结束并结算」「继续进度」）里
也有「结束并结算」四个字；`_screen_kind()` 的 pause 判据是
`PAUSE_LEAVE + SETTLE_FORBIDDEN`（「暂离」**或**「结束并结算」）⇒ 大厅被当 pause
⇒ flow 去点「暂离」点空（page 上没有暂离）/ 卡住，进不了续档。

修：pause 只认「暂离」（真暂停面板固定有它；RESET_CROP_PAUSE @1349,895）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FIXTURE = ROOT / "tests" / "data" / "du_home_cycle_lobby.png"


def test_lobby_frame_is_du_home():
    """实机大厅帧（周期演算 9/13）⇒ du_home（不是 pause）。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    img = cv2.imdecode(np.fromfile(str(FIXTURE), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None and img.shape == (2160, 3840, 3), "fixture 必须是 4K BGR"
    assert R._screen_kind(bgr=img) == "du_home"


def test_pause_criterion_requires_zanli():
    """源码守卫：pause 判据不许再把「结束并结算」算进来。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8"
    )
    assert "_UK.PAUSE_LEAVE + _UK.SETTLE_FORBIDDEN" not in src, "暂停判据又混进了「结束并结算」"
    assert "_frame_region_has(RESET_CROP_PAUSE_WIDE, _UK.PAUSE_LEAVE, rows=_rows)" in src
