# -*- coding: utf-8 -*-
"""ROI 快判（2026-12-16，作者：「每个区域的特征点所处范围提取出来作为 ROI，大幅优化速度」）。

实测结论（见 runner._screen_kind_roi 的 docstring）：全屏 OCR 在 4K 实机帧上 ~1.8~2.0s，
裁一块小区域 OCR 0.2~0.3s；但把很多块串成级联会让**非快判界面**更慢（event_panel 2.8→4.9s）。
所以只保留命中率最高、最便宜的两个：
  ① pause（右下「暂离」小裁剪）
  ② in_run / adventure_exit（左上阶段行裁剪）
其余状态照旧走全屏判据链。

本文件钉三件事：
1. 这两个 fast 状态在实机帧上必须**直接命中**（ROI 悄悄失效会退化成全屏 2 秒）；
2. 其它状态必须返回 None（交回完整链，不猜）；
3. 注入 rows（monkeypatch `_ocr_frame_norm`）时必须跳过 ROI。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FIX = ROOT / "tests" / "fixtures" / "ui"
DATA = ROOT / "tests" / "data"


def _load(name):
    import cv2
    import numpy as np

    for base in (FIX, DATA):
        p = base / name
        if p.is_file():
            return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    pytest.skip(f"缺用例图 {name}")


@pytest.mark.parametrize("name,want", [
    ("pause__暂停面板.png", "pause"),
    ("in_run__事件在正面_标题牌1.png", "in_run"),
])
def test_roi_hits_expected_kind(name, want):
    """实机帧上 ROI 快判必须直接命中（不回落全屏）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    img = _load(name)
    kind, _rows = R._screen_kind_roi(img)
    assert kind == want, f"{name}: ROI 命中 {kind}（应为 {want}）"


@pytest.mark.parametrize("name", [
    "mask_select__选择一张面具.jpg",
    "supply_popup__列车补给.png",
    "station_select__选择下一站.png",
    "du_home__乐园漫记.png",
])
def test_roi_misses_fall_back_to_full_chain(name):
    """不在快判表里的界面：ROI 必须返回 None（交回完整链），不许猜一个。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    img = _load(name)
    kind, _rows = R._screen_kind_roi(img)
    assert kind is None, f"{name}: ROI 不该命中，却给了 {kind}"


def test_roi_skipped_when_ocr_frame_norm_injected(monkeypatch):
    """注入 rows（monkeypatch `_ocr_frame_norm`）时必须跳过 ROI，走注入的那份 rows。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    rows = [("提示", 0.50, 0.38), ("确认", 0.61, 0.62), ("取消", 0.40, 0.62)]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(rows), raising=False)

    def _boom(*_a, **_k):
        raise AssertionError("ROI 不该在注入 rows 时被调用")

    monkeypatch.setattr(R, "_screen_kind_roi", _boom, raising=False)
    img = _load("du_home__乐园漫记.png")
    assert R._screen_kind(bgr=img) == "du_confirm"


def test_source_has_roi_cascade():
    """静态守卫：`_screen_kind` 里确实接了 `_screen_kind_roi`，且保留了「被替换就跳过」。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8"
    )
    assert "_OCR_FRAME_NORM_ORIG = _ocr_frame_norm" in src
    assert "if _ocr_frame_norm is _OCR_FRAME_NORM_ORIG:" in src
    assert "_screen_kind_roi(bgr)" in src
