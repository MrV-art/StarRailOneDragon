# -*- coding: utf-8 -*-
"""G3 回归：**唯一抓帧来源** `frame_source`（2026-12-16）。

G3 之前 4 条抓图路径各自实现一套「找窗口 → DWM 物理矩形 → 抓帧 → 校验」：
  runner._frame_grab / Screenshot.capture_native / take_screenshot / tools/dbg/shot.py
现在：`frame_source.grab4k` 是唯一实现，其它只是视图：
  runner._frame_grab_uncached → frame_source.grab4k
  Screenshot.capture_native   → frame_source.grab4k
  bridge.make_frame_provider  → frame_source.to_std(grab4k)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

M7A = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"
COMPAT = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_compat"


def test_to_std_4k_to_1920():
    from sr_od.app.div_uni.m7a_port import frame_source as FS

    img = np.zeros((2160, 3840, 3), dtype=np.uint8)
    out = FS.to_std(img)
    assert out is not None and out.shape == (1080, 1920, 3)
    assert FS.to_std(out) is out, "已经是 1920×1080 时不要重复 resize"
    assert FS.to_std(None) is None


def test_runner_and_compat_delegate_to_frame_source():
    """抓帧只有一份实现：runner / compat / bridge 都调 frame_source。"""
    runner = (M7A / "runner.py").read_text(encoding="utf-8")
    i = runner.index("def _frame_grab_uncached")
    j = runner.index("\n\ndef ", i + 10)
    assert "frame_source" in runner[i:j], "runner._frame_grab_uncached 必须走 frame_source"

    ss = (COMPAT / "screenshot.py").read_text(encoding="utf-8")
    i = ss.index("def capture_native")
    j = ss.index("\n    def take_screenshot", i)
    assert "frame_source" in ss[i:j], "capture_native 必须走 frame_source"

    br = (COMPAT / "one_dragon_bridge.py").read_text(encoding="utf-8")
    i = br.index("def make_frame_provider")
    j = br.index("\n\ndef ", i + 10)
    seg = br[i:j]
    assert "frame_source" in seg, "make_frame_provider 必须走 frame_source"
    assert "frame = controller.get_screenshot()" not in seg, "不许再自己走 controller 的截图通道"


def test_capture_native_returns_bgr_and_size(monkeypatch):
    from sr_od.app.div_uni.m7a_compat import screenshot as SS
    from sr_od.app.div_uni.m7a_port import frame_source as FS

    fake = np.zeros((2160, 3840, 3), dtype=np.uint8)
    monkeypatch.setattr(FS, "grab4k", lambda hwnd=None: fake)
    img, size = SS.Screenshot.capture_native("崩坏：星穹铁道")
    assert img.shape == (2160, 3840, 3)
    assert size == (3840, 2160)


def test_frame_source_has_contract_calls():
    """grab4k 必须过 frame_contract（尺寸断言 + 颜色校验），不许 resize。"""
    src = (M7A / "frame_source.py").read_text(encoding="utf-8")
    i = src.index("def grab4k")
    j = src.index("\n\ndef ", i + 10)
    seg = src[i:j]
    assert "frame_contract" in seg and "assert_frame" in seg
    assert ".resize(" not in seg, "grab4k 里不许 resize（放大掩盖尺寸错）"

def test_grab4k_short_cache_and_invalidate(monkeypatch):
    """★ 2026-12-29（优化 5）：grab4k 短缓存（0.2s）——同一瞬间连抓共用一帧；invalidate() 后必须重抓。"""
    from sr_od.app.div_uni.m7a_port import frame_contract as FC
    from sr_od.app.div_uni.m7a_port import frame_source as FS

    fake = np.zeros((2160, 3840, 3), dtype=np.uint8)
    calls = []
    monkeypatch.setattr(FS, "game_hwnd", lambda: 123)
    monkeypatch.setattr(FC, "frame_rect", lambda h: (0, 0, 3840, 2160))
    monkeypatch.setattr(FC, "grab_bgr", lambda rect: calls.append(1) or fake)
    monkeypatch.setattr(FC, "assert_frame", lambda *a, **k: None)
    monkeypatch.setattr(FS, "_COLOR_CHECKED", True)
    FS.invalidate()
    a = FS.grab4k()
    b = FS.grab4k()
    assert a is b and len(calls) == 1, "短缓存内应共用同一帧"
    FS.invalidate()
    FS.grab4k()
    assert len(calls) == 2, "invalidate 后必须重抓"


def test_obs_invalidate_clears_frame_cache():
    from sr_od.app.div_uni.m7a_port import runner as R

    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _obs_invalidate")
    j = src.index("\n\ndef ", i + 10)
    assert "invalidate()" in src[i:j], "动作后要作废抓帧短缓存"
