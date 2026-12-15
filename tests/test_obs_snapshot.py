# -*- coding: utf-8 -*-
"""P1 观测快照：一步一帧一 OCR（2026-12-15 作者：「这些抓帧如果是同一张图的话其实可以合并」）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402

from sr_od.app.div_uni.m7a_port import runner as R  # noqa: E402


def test_step_frame_is_grabbed_once_and_invalidated_by_action(monkeypatch):
    calls = {"n": 0}

    def fake_grab():
        calls["n"] += 1
        return "FRAME%d" % calls["n"]

    monkeypatch.setattr(R, "_frame_grab_uncached", fake_grab)
    R._obs_begin()
    try:
        a = R._frame_grab()
        b = R._frame_grab()
        assert a == b == "FRAME1"
        assert calls["n"] == 1, "一步内只许抓一次帧"
        R._obs_invalidate()          # 发过输入 ⇒ 必须重抓
        c = R._frame_grab()
        assert c == "FRAME2" and calls["n"] == 2
    finally:
        R._obs_end()
    # 步外不缓存（行为与改前一致）
    R._frame_grab()
    assert calls["n"] == 3


def test_ocr_is_computed_once_per_frame(monkeypatch):
    class FakeOCR:
        def __init__(self):
            self.calls = 0

        def recognize(self, img):
            self.calls += 1
            return []

    from sr_od.app.div_uni.m7a_compat import auto as _auto

    fake = FakeOCR()
    monkeypatch.setattr(_auto, "_ocr", fake, raising=False)
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    R._obs_begin()
    try:
        R._OBS["bgr"] = img
        R._ocr_frame_norm(img)
        R._ocr_frame_norm(img)
        assert fake.calls == 1, "同一帧只许 OCR 一次"
        R._obs_invalidate()
        R._ocr_frame_norm(img)
        assert fake.calls == 2, "动作后同一对象也须重 OCR"
    finally:
        R._obs_end()
    R._OBS["bgr"] = None


def test_flow_step_wraps_obs_and_actions_invalidate():
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "_obs_begin()" in src and "_obs_end()" in src
    i = src.index("def flow_step_once(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "_obs_begin()" in body and "_obs_end()" in body
    for prim in ("def _send_key_raw(", "def _send_click_norm(", "def _park_cursor_mid(", "def _left_click("):
        k = src.index(prim)
        seg = src[k:k + 1400]
        assert "_obs_invalidate()" in seg, f"{prim} 之后必须作废快照"
    auto = (ROOT / "src/sr_od/app/div_uni/m7a_compat/automation.py").read_text(encoding="utf-8")
    assert "_ACTION_HOOKS" in auto and "_notify_action()" in auto
