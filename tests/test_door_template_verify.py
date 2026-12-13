# -*- coding: utf-8 -*-
"""门识别：粉色候选必须过模板校核（作者 2026-12-13 裁决 A）。

事故（2026-12-13 21:0x 财富区 11/13）：
    盲走复查把**招财猫招牌**当成"门已睁眼"（宽=0px 就露馅）⇒ 盲走计数被清零
    ⇒ 12 步预算永远走不完（1/12 → 6/12 → 清 0 → 1/12 …）。

实测 6 帧（真机）：

| 帧 | 模板最高分 |
|---|---|
| 真门 209 / 329 / 1020px | 0.803 / 0.703 / **0.611** |
| 事件页 / 宝箱近 / 招财猫招牌 | 0.384 / 0.358 / **0.326** |

⇒ 阈值 **0.50**（两侧余量 ≥0.11）；而旧默认 0.65 会漏掉贴脸门（0.611）。
粉色本体判据原来**不做模板校核**，所以招牌能混进来。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SHOTS = Path("D:/_GAME_miHoYoAutomation/debug_shots")
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

cv2 = pytest.importorskip("cv2")


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _frame(path, size=(3840, 2160)):
    if not Path(path).is_file():
        pytest.skip(f"缺帧：{path}")
    img = cv2.imread(str(path))
    assert img is not None
    return cv2.resize(img, size, interpolation=cv2.INTER_CUBIC)


def test_template_threshold_default_is_half():
    """默认阈值必须是 0.50（0.65 会漏贴脸门 0.611）。"""
    import inspect

    sig = inspect.signature(_R()._find_door_by_templates)
    assert sig.parameters["min_score"].default == 0.50


def test_pink_requires_template_verification():
    """源码：粉色候选返回前必须调 `_find_door_by_templates(..., min_score=0.50)`。"""
    text = SRC.read_text(encoding="utf-8")
    i = text.index("def _pink_door_box(")
    body = text[i:i + 3000]
    assert "_find_door_by_templates(bgr=bgr, min_score=0.50)" in body, "粉色没做模板校核"
    after = body.split("_find_door_by_templates", 1)[1]
    assert "if _tb is None:" in after and "return None" in after, \
        "模板校核失败时必须 return None"


@pytest.mark.parametrize("name,path,expect", [
    ("真门_贴脸", SHOTS / "door_fp_check.png", True),
    ("真门_近", SHOTS / "single_pre.png", True),
    ("真门_中", _ROOT / "debug" / "frames" / "20261211" / "0005_095254.jpg", True),
    ("招牌_假阳性", SHOTS / "fp_eyes_now.png", False),
    ("事件页_无门", SHOTS / "ev_now2.png", False),
    ("宝箱近_无门", _HERE / "data" / "chest_wealth_near.png", False),
])
def test_pink_door_box_on_real_frames(name, path, expect):
    """真机 6 帧：真门必须命中，非门必须被拒（模板校核生效）。"""
    box = _R()._pink_door_box(bgr=_frame(path))
    assert (box is not None) is expect, f"{name}: 期望 {expect}，实际 {box}"


def test_door_width_never_zero_when_found():
    """找到门时宽度必须 >0（旧 bug：宽=0 还判"门已睁眼"）。"""
    R = _R()
    box = R._pink_door_box(bgr=_frame(SHOTS / "door_fp_check.png"))
    assert box is not None
    w = R._door_width(box)
    assert w > 100, f"门宽 {w} 不合格"
