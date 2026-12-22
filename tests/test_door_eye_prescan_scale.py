# -*- coding: utf-8 -*-
"""眼睛模板**预扫尺度要过下游 ed 门槛**（2026-12-22 作者裁 A；run51/52/54「刚见过门」根因）。

事故：run54 13:38:48 睁眼门（宽 581）→ 转向 → 13:38:58 帧 `0471_133858.jpg`
    `_find_eyes_by_template` 半分辨率预扫第一名落在 **0.22 极小尺度**（0.707，别处白色小点），
    真眼的 1.692 尺度（0.613，第 3）被挤出 `±1 档` 精扫窗口 ⇒ 全分辨率只精扫 0.22/0.246/0.276
    ⇒ 眼径 16~18px 过不了 `0.008*fw=30.7` 门槛 ⇒ **整扇门漏掉** ⇒ 门态 unknown ⇒ 走位 8 步 ⇒ 强制重置。
修：预扫只比「下游 ed 门槛（0.008*fw ~ 0.09*fw）过得去」的尺度（`_eye_scale_passes_ed_gate`），
    模板法与锚点法共用 `_eye_ed_ok`；**阈值一个都没改**。
fixture：`tests/data/20261222-133858_door_open_prescan.jpg` = 实机帧 0471_133858.jpg（run54）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
DATA = ROOT / "tests" / "data"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FRAME_0471 = DATA / "20261222-133858_door_open_prescan.jpg"
OPEN_FIXTURES = ("door_open_near_4k.jpg", "door_open_mid_4k.jpg", "door_open_midnear_4k.jpg")
NON_OPEN_FIXTURES = ("closed_door_4k.jpg", "closed_door_near_4k.jpg", "station_select_zhuanhua.jpg")


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _img(name):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    p = DATA / name
    assert p.is_file(), f"缺 fixture：{p}"
    img = cv2.imdecode(np.fromfile(str(p), dtype="uint8"), cv2.IMREAD_COLOR)
    assert img is not None
    return img


def _func_body(name: str) -> str:
    src = SRC.read_text(encoding="utf-8")
    i = src.index("def %s(" % name)
    j = src.index("\ndef ", i + 1)
    return src[i:j]


def test_scale_gate_matches_downstream_ed_limits():
    """门槛就是下游那对 0.008/0.09：4K 上 0.22~0.388 档过不去、0.434 起过得去（1080 同比例）。"""
    R = _R()
    for fw, rel in ((3840, 1.0), (1920, 0.5)):
        assert R._eye_scale_passes_ed_gate(0.22, fw, rel, 108) is False
        assert R._eye_scale_passes_ed_gate(0.246, fw, rel, 108) is False
        assert R._eye_scale_passes_ed_gate(0.388, fw, rel, 108) is False
        assert R._eye_scale_passes_ed_gate(0.486, fw, rel, 108) is True
        assert R._eye_scale_passes_ed_gate(1.692, fw, rel, 108) is True
    # 0.434 档卡在四舍五入边界上：4K side=47→ed 31.3 ≥ 30.72（过）；1080 side=23→ed 15.34 < 15.36（不过）
    assert R._eye_scale_passes_ed_gate(0.434, 3840, 1.0, 108) is True
    assert R._eye_scale_passes_ed_gate(0.434, 1920, 0.5, 108) is False
    # 目视核对边界：0.434 档 ed=31.3 ≥ 0.008*3840=30.72；0.388 档 ed=27.3 < 30.72
    assert R._eye_ed_ok(int(round(108 * 0.434)) * R.EYE_CIRCLE_IN_TPL, 3840) is True
    assert R._eye_ed_ok(int(round(108 * 0.388)) * R.EYE_CIRCLE_IN_TPL, 3840) is False


def test_source_prescan_filters_scales_before_matching():
    """两道预扫（主判据 + 锚点兜底）都必须在 matchTemplate 之前过 ed 门槛；不许再用散落字面量。"""
    tpl_body = _func_body("_find_eyes_by_template")
    anchor_body = _func_body("_find_door_by_eye_anchor")
    assert "_eye_scale_passes_ed_gate(" in tpl_body, "主判据预扫必须过滤过不了 ed 门槛的尺度"
    assert tpl_body.index("_eye_scale_passes_ed_gate(") < tpl_body.index("matchTemplate(gray_half"), (
        "过滤必须在预扫 matchTemplate 之前（否则还是被小尺度高分带走）")
    assert "_eye_scale_passes_ed_gate(" in anchor_body, "锚点兜底预扫也要同一过滤（否则真眼档挤不进前 6）"
    src = SRC.read_text(encoding="utf-8")
    assert "0.008 * fw <= ed" not in src and "0.09 * fw" not in src, (
        "ed 门槛只许在 _eye_ed_ok / EYE_ED_RATIO_MIN|MAX 一处（防预扫与下游又各写一份）")


def test_real_frame_0471_door_is_found():
    """run54 0471_133858：预扫过滤后真眼档（1.692）进得了精扫 ⇒ 命中门（宽≈580）。"""
    R = _R()
    img = _img(FRAME_0471.name)
    box, ed, score = R._find_eyes_by_template(bgr=img)
    assert box is not None, "0471 实机帧门又漏检了（预扫尺度过滤被改回去了？）"
    w = int(box[1][0] - box[0][0])
    assert 500 <= w <= 660, f"门宽异常：{w}（run54 实测 581）"
    assert 100 <= ed <= 150, f"眼径异常：{ed}"
    assert score >= R.EYE_NCC_MIN, f"配对分 {score} 低于阈值"
    state, _box = R._door_lock_state(bgr=img)
    assert state == "open", f"0471 应判 open，实际 {state!r}"


def test_open_fixtures_still_hit():
    """正样本不退步（近/中/中近 4K 睁眼门）。"""
    R = _R()
    for name in OPEN_FIXTURES:
        box, ed, score = R._find_eyes_by_template(bgr=_img(name))
        assert box is not None, f"{name} 睁眼门漏检了"
        assert ed > 0 and score >= R.EYE_NCC_MIN, f"{name} 分/径异常：{score}/{ed}"


def test_closed_and_non_door_fixtures_stay_rejected():
    """负样本不许因为「尺度过滤后开始精扫真尺度」而变假阳性（闭眼门/非门画面）。"""
    R = _R()
    for name in NON_OPEN_FIXTURES:
        img = _img(name)
        box, _ed, _score = R._find_eyes_by_template(bgr=img)
        assert box is None, f"{name} 被眼睛模板误判成睁眼门（假阳性）"
        assert R._door_lock_state(bgr=img)[0] != "open", f"{name} 被判成 open（假阳性）"
