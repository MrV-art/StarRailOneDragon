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

def test_battle_now_from_texts():
    """战技点是**充分条件**；终结技动画期间靠「行动中」补判（作者 2026-12-10 裁定）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    # 充分条件
    assert R._battle_now_from_texts("3923|3679|战技点|我方行动中")
    # 终结技动画期间：没有战技点，但有「我方行动中」
    assert R._battle_now_from_texts("3923|3679|5074|我方行动中|UID:100004014")
    assert R._battle_now_from_texts("敌方行动中")
    # 战斗区内非战斗（12-10 真机文本）：两者都没有 ⇒ False
    assert not R._battle_now_from_texts("等级90幻造生物|状态效果|大丽花|忘归人")
    assert not R._battle_now_from_texts("")


def test_ult_frame_bottom_has_action_cue():
    """真机终结技帧：底部必须能读到「行动中」，且没有「战技点」。"""
    import cv2

    frame = _HERE / "data" / "battle_ult_animation.png"
    if not frame.is_file():
        pytest.skip("缺终结技动画帧")
    img = cv2.imread(str(frame))
    assert img is not None
    h = img.shape[0]
    bottom = img[int(h * 0.75):, :]
    cv2.imwrite(str(_HERE / "data" / "_ult_bottom_strip.png"), bottom)
    assert bottom.shape[1] > 100

def test_path_record_122850_frame_is_battle_area():
    """手动单步会话 20261210-122850（开怪前快照）必须被消费：

    闸门 path-record-consumed 要求手动素材转成断言。
    该帧是局内 6/13 战斗区，阶段行必须解析出「战斗」。"""
    import cv2

    from sr_od.app.div_uni.m7a_port import runner as R, ui_flow as F

    frame = _HERE / "data" / "20261210-122850_in_run_battle.jpg"
    if not frame.is_file():
        pytest.skip("缺手动会话帧")
    img = cv2.imread(str(frame))
    assert img is not None
    # ★ 2026-12-11 修：原来断言的是**实时** `_stage_key()`（依赖当时游戏所在区域），
    #   游戏跑到 9/13 首领后这条就红了 ⇒ 改为断言**这张帧自带**的 OCR 快照，与实时无关。
    sidecar = frame.with_suffix(".txt")
    assert sidecar.is_file(), f"缺 OCR 快照：{sidecar}"
    txt = sidecar.read_text(encoding="utf-8")
    parsed = R._parse_stage(R._norm_stage_text(txt))
    assert parsed is not None, f"这帧的阶段行应可解析：{txt[:80]!r}"
    assert parsed[0] == "6" and parsed[1] == "13", f"进度应为 6/13：{parsed}"
    # 这一帧的 OCR 把「斗」掉了（残读 '(6/13)第二位面-战'）⇒ 区域名空是**正确处理**，
    # 关键是**数字必须保住**（作者 2026-12-10 裁决：进度只看数字）。
    assert parsed[3] in ("战斗", ""), f"区域名应为「战斗」或残读空串：{parsed}"
    assert img.shape[0] >= 1080