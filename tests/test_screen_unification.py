# -*- coding: utf-8 -*-
"""工程治理 G1：两套界面判定合一（2026-12-15，作者：「先把工程这套屎山处理好」）。

背景：`runner._screen_kind()`（23 状态、OCR）与 `m7a_compat.screen.current_screen()`
（OneDragon 7 个名字、模板+OCR）是**两套判定**，同一个界面两边能给不同答案：
  · 被顶下线弹窗：`_screen_kind='kicked'`，`current_screen='unknown'` ⇒ 恢复链按 ESC 白走
  · 大世界：`_screen_kind='unknown'`（根本没这个状态），`current_screen='main'`
现在：`_screen_kind()` 是**唯一判定**（新增 `main` 大世界状态）；
      `current_screen()` 只做「名字对照 + 缓存」。
详见 `docs/工程治理-屎山清理路线图.md` G1。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

WORLD_FRAME = ROOT / "tests" / "data" / "world_main__大世界.png"


def _imread(path: Path):
    import cv2
    import numpy as np

    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.skipif(not WORLD_FRAME.is_file(), reason="缺大世界 fixture")
def test_screen_kind_recognizes_world_on_real_frame():
    """实机大世界帧（2026-12-15 23:41，恢复链回到观景车厢）→ `main`。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    img = _imread(WORLD_FRAME)
    assert img is not None
    assert R._screen_kind(bgr=img) == "main"


def test_offline_frame_does_not_consult_live_f_prompt(monkeypatch):
    """★ 2026-12-17：实机停在「差分宇宙入口」时 `_screen_kind(大世界帧)` 被判 world_entrance ——
    `_screen_kind(bgr=帧)` 里 `_f_prompt()` 读的是**实时屏**（离线判定必须只看传进来的帧）。
    """
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_f_prompt", lambda *a, **k: True)
    monkeypatch.setattr(R, "_prompt_label", lambda *a, **k: "差分宇宙")
    img = _imread(WORLD_FRAME)
    assert img is not None
    assert R._screen_kind(bgr=img) == "main"

def test_world_template_not_false_positive_on_other_fixtures():
    """`main.png` 模板在其它界面 fixture 上不许误报（标定：37 张最高 < 0.60）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    for name in ("mask_select__选择一张面具.jpg", "choice_selected_4k.png"):
        p = ROOT / "tests" / "data" / name
        if not p.is_file():
            continue
        img = _imread(p)
        assert img is not None
        assert R._main_screen_score(img) < 0.82, name


def test_current_screen_delegates_to_screen_kind(monkeypatch):
    """`current_screen()` 不再自己判界面：把 `_screen_kind` 打桩，名字必须跟着变。"""
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_compat import screen as S

    cases = {
        "in_run": "divergent_in_run",
        "choice_page": "divergent_in_run",
        "mask": "divergent_in_run",
        "station_select": "divergent_in_run",
        "pause": "divergent_in_run",
        "du_home": "divergent_main",
        "main": "main",
        "world_entrance": "main",
        "kicked": "unknown",
        "login": "unknown",
        "guide": "unknown",
        "unknown": "unknown",
    }
    for kind, want in cases.items():
        monkeypatch.setattr(R, "_screen_kind", lambda *_a, _k=kind, **_kw: _k, raising=False)
        S._CACHE["screen"] = None
        assert S.current_screen() == want, kind
