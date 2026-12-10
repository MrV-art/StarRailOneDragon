# -*- coding: utf-8 -*-
"""战斗区识别回归（作者 2026-12-10 C 方案）+ 钉住三处真因。

素材：
  tests/data/battle_area_6_13_4k.jpg     实机 4K 帧（局内 6/13 第二位面-战斗）
  tests/data/battle_area_strip_4k.jpg   按 IN_RUN_LINE_CROP 裁出的条带（1536x194）

线上真实管线（不是模拟）：
    4K 帧 → 裁 IN_RUN_LINE_CROP → OCR → 归一化 → _parse_stage → 区域名
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))
if str(_ROOT / "src" / "sr_od" / "app" / "div_uni") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src" / "sr_od" / "app" / "div_uni"))

FRAME = _HERE / "data" / "battle_area_6_13_4k.jpg"
STRIP = _HERE / "data" / "battle_area_strip_4k.jpg"


def _cv2():
    return pytest.importorskip("cv2")


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _ocr_texts(img):
    pytest.importorskip("div_uni_auto")
    import div_uni_auto as DU

    return DU._texts(DU.ocr_items(img))


# ---------------------------------------------------------------- 素材存在性
def test_battle_area_assets_exist():
    assert FRAME.is_file(), f"缺素材：{FRAME}"
    assert STRIP.is_file(), f"缺素材：{STRIP}"


# ---------------------------------------------------------------- 真实管线
def test_strip_ocr_yields_battle_station():
    """条带 OCR → 归一化 → 解析，区域必须是「战斗」。"""
    cv2 = _cv2()
    R = _runner()
    img = cv2.imread(str(STRIP))
    assert img is not None
    texts = _ocr_texts(img)
    norm = R._norm_stage_text("".join(texts))
    parsed = R._parse_stage(norm)
    assert parsed is not None, f"条带解析失败：texts={texts} norm={norm!r}"
    assert parsed[3] == "战斗", f"区域名应为战斗，实际 {parsed[3]!r}"


def test_battle_area_requires_engage():
    """战斗区必须被判定为「要先开怪」（_area_needs_engage_first 的判据链）。"""
    cv2 = _cv2()
    R = _runner()
    img = cv2.imread(str(STRIP))
    parsed = R._parse_stage(R._norm_stage_text("".join(_ocr_texts(img))))
    assert parsed is not None
    assert parsed[3] in R.BATTLE_AREA_TYPES, f"{parsed[3]!r} 不在 {R.BATTLE_AREA_TYPES}"


def test_full_frame_strip_matches_saved_strip():
    """整帧按当前 crop 裁出来的条带，必须与保存的条带尺寸一致（防 crop 被改小）。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_compat import screen

    img = cv2.imread(str(FRAME))
    H, W = img.shape[:2]
    crop = screen.IN_RUN_LINE_CROP
    cw, ch = int(crop[2] * W), int(crop[3] * H)
    saved = cv2.imread(str(STRIP))
    assert (cw, ch) == (saved.shape[1], saved.shape[0]), (
        f"crop 与素材条带尺寸不符：crop→{(cw, ch)} 素材→{saved.shape[1], saved.shape[0]}")


# ---------------------------------------------------------------- 三处真因（防回退）
def test_crop_covers_text_fully():
    """① 裁剪带必须从 y=0 起、高度 ≥ 0.085（2026-12-10：0.055 会把文字横切）。"""
    from sr_od.app.div_uni.m7a_compat import screen

    x, y, w, h = screen.IN_RUN_LINE_CROP
    assert y <= 0.001, f"裁剪带应从 y=0 开始，实际 {y}"
    assert h >= 0.085, f"裁剪带高度 {h} 太小，会横切文字"
    assert w >= 0.35, f"裁剪带宽度 {w} 太小，可能切掉「-战斗」"


def test_thin_strip_not_upscaled():
    """② 细长条带不许被放大（放大后 ppocrv5 反而读空）。"""
    from sr_od.app.div_uni.m7a_compat import automation

    cls = automation._OcrEngine
    assert hasattr(cls, "_need_upscale"), "缺少放大判据"
    # 614x59（宽高比 10.4）不得放大；90x60 的小方块应放大
    assert cls._need_upscale(614, 59) is False, "细长条带被放大 ⇒ 会读空"
    assert cls._need_upscale(90, 60) is True, "小方块应放大"


def test_stage_text_uses_get_all_text():
    """③ 阶段行必须走 get_all_text（拼接全部文字），否则只拿到后半段。"""
    import inspect

    R = _runner()
    src = inspect.getsource(R._stage_text)
    assert "get_all_text" in src, "_stage_text 没有用 get_all_text ⇒ 会丢前半段"
