# -*- coding: utf-8 -*-
"""暂停面板「淡入中就点暂离」⇒ 点空（2026-12-18 run30 的 leave_target 帧）。

实测该 ROI（暂离白条）亮度：
    淡入中   mean 120~139 / 白像素占比 0.0
    完全显示 mean 203~205 / 白占比 0.73
判据：mean >= 180 且 白占比 >= 0.30。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

SHOTS = ROOT / "tests" / "data" / "pause_panel"   # ★ 2026-12-20 拷入仓库（原来读 debug/，CI 上会 skip）


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _imread(p):
    import cv2

    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize(
    "name,expect",
    [
        ("leave_target_20261218-013731.jpg", False),
        ("leave_target_20261218-013742.jpg", False),
        ("leave_target_20261218-013750.jpg", False),
        ("leave_target_20261218-013816.jpg", True),
    ],
)
def test_pause_panel_ready_on_real_frames(name, expect):
    p = SHOTS / name
    assert p.is_file(), "缺实机帧 %s" % name
    R = _R()
    img = _imread(p)
    assert img is not None
    assert R._pause_panel_ready(img) is expect


def test_pause_panel_ready_brightness_bounds():
    R = _R()
    white = np.full((1080, 1920, 3), 250, np.uint8)
    grey = np.full((1080, 1920, 3), 130, np.uint8)
    assert R._pause_panel_ready(white) is True
    assert R._pause_panel_ready(grey) is False


def test_pause_branches_wait_ready_before_click():
    """两个 pause 分支都必须先 _wait_pause_panel_ready，再点「暂离」。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8"
    )
    for marker in ('if kind == "pause":', 'elif kind == "pause":'):
        i = src.index(marker)
        block = src[i:i + 700]
        assert "_wait_pause_panel_ready" in block, marker
        assert block.index("_wait_pause_panel_ready") < block.index('_click_reset_button("暂离"'), marker


def test_wait_timeout_leaves_evidence():
    """2026-12-21（run44）：超时要打 ROI 数值并存帧 `pause_notready_*.jpg`（现场取证）。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    i = src.index("def _wait_pause_panel_ready")
    seg = src[i:i + 2600]
    assert "暂停面板等 %.1fs 仍未就绪：ROI 均值=%.1f 白占比=%.3f" in seg
    assert "pause_notready_%s.jpg" in seg
