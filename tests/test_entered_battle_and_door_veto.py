# -*- coding: utf-8 -*-
"""进战判据 + 门判定误报 —— 2026-12-30 08:36 实机（run_daily 第二轮验证）。

现象（1/13 战斗区）：
  08:36:50 `开怪成功：第 1 次「贴近+平A」（阶段行 ('1','13','?','') → '(1/13)第一位面-战斗V'）`
  —— 其实没进战（怪「裂界造物 Lv86」还睡着）；之后 12 分钟反复
  「**睁眼门** 已居中 cx=1937 宽=412 ⇒ 走一步 W 1.40s」不走动（门宽纹丝不动）。
两条根因：
  A) `_entered_battle(key0, k)` 用整 tuple 比较 `k != key0` —— `_parse_stage` 在区域名 OCR 认不出时
     把 station 置 ''（12-10「不丢整行」），平A 后区域名读成「战斗V」→ canon 成「战斗」⇒ key 变
     （''→战斗），数字 1/13 根本未变 ⇒ 误报进战。
  B) 门判定：帧 3313_083656（04:36:56）真门在中上方**闭眼**（带 Z），`_door_lock_state` 却 open、
     框 ((1731,1536),(2144,2128)) 宽 413 = **脚下粉色圆垫**。来源：`_find_door_by_eye_anchor`
     （锚点眼+相似变换兜底）分数 0.490 命中；`_door_lock_state` 拿到 `_by_eyes` 直接 open，
     不再看 `_door_has_eyes`（该框实测 False）、粉体 None、闭眼模板 0.438。
修（作者「上面都做」）：
  A) `_entered_battle` 比 `(cur,total)`（station 只有两边都非空时才参与比较）。
  B1) 锚点兜底配对分下限 `_EYE_ANCHOR_PAIR_MIN=0.55`（真命中 0.688~0.768，误报 0.490）。
  B2) 几何否决：眼睛中点 y>0.80H 或 框底 y2>0.95H ⇒ 不是门（锚点循环 + `_door_lock_state` 各一道）。
  B3) 锚点命中分 < `_EYE_ANCHOR_GEO_SCORE`(0.65) 时还要 `_door_has_eyes` 二次确认。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FLOOR_FRAME = ROOT / "tests" / "data" / "door_false_floor_20261230.jpg"
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _img():
    assert FLOOR_FRAME.is_file(), "缺素材 door_false_floor_20261230.jpg"
    img = cv2.imread(str(FLOOR_FRAME))
    assert img is not None
    return img


def test_entered_battle_ignores_station_ocr_jitter(monkeypatch):
    """A：同一区（cur,total 不变）只是区域名从 '' 变 '战斗' ⇒ 不算进战。"""
    R = _R()
    monkeypatch.setattr(R, "_in_battle_now", lambda: (_ for _ in ()).throw(AssertionError("不该问 HUD")))
    assert R._entered_battle(("1", "13", "?", ""), ("1", "13", "?", "战斗")) is False
    assert R._entered_battle(("1", "13", "?", "战斗"), ("1", "13", "?", "")) is False
    assert R._entered_battle(("1", "13", "?", "战斗"), ("2", "13", "?", "战斗")) is True
    assert R._entered_battle(("1", "13", "?", "战斗"), ("1", "13", "?", "首领")) is True


def test_entered_battle_none_stage_checks_hud(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_in_battle_now", lambda: True)
    assert R._entered_battle(("1", "13", "?", ""), None) is True
    monkeypatch.setattr(R, "_in_battle_now", lambda: False)
    assert R._entered_battle(("1", "13", "?", ""), None) is False


def test_false_floor_frame_is_not_open_door():
    """B2：脚下粉色圆垫那帧不得再判 open（原来 open + 框 (1731,1536)-(2144,2128)）。"""
    R = _R()
    state, box = R._door_lock_state(bgr=_img())
    assert state != "open", f"地板帧被当成睁眼门：{state!r} {box!r}"


def test_anchor_fallback_no_longer_accepts_low_score_floor():
    """B1：锚点兜底对那帧返回 None（配对分 0.490 < 0.55）。"""
    R = _R()
    box, _ed, _score = R._find_door_by_eye_anchor(bgr=_img())
    assert box is None


def test_anchor_fallback_real_frames_still_hit():
    """B1/B3 不退步：斜视角真门帧仍由锚点兜底命中（分数 ≥0.6）。"""
    R = _R()
    for name in ("pi_result.png", "turn_move_only.png"):
        p = ROOT / "debug" / "shots" / name
        if not p.is_file():
            pytest.skip(f"缺帧 {name}")
        img = cv2.imread(str(p))
        box, _ed, score = R._find_door_by_eye_anchor(bgr=img)
        assert box is not None, f"{name} 锚点兜底丢门"
        assert score >= 0.6, f"{name} 分数退步：{score}"


def test_source_guards_for_fixes():
    src = RUNNER.read_text(encoding="utf-8")
    i = src.index("def _entered_battle(")
    j = src.index("\ndef ", i + 10)
    seg = src[i:j]
    assert "(k[0], k[1]) != (key0[0], key0[1])" in seg, "A：进战要比 (cur,total)"
    assert "return k != key0" not in seg, "A：不许回退到整 tuple 比较"
    assert "_EYE_ANCHOR_PAIR_MIN = 0.55" in src
    assert "_EYE_ANCHOR_GEO_SCORE = 0.65" in src
    i2 = src.index("def _door_lock_state(")
    j2 = src.index("\ndef ", i2 + 10)
    seg2 = src[i2:j2]
    assert "几何否决" in seg2 and "0.80 * _h_b" in seg2 and "0.95 * _h_b" in seg2
    i3 = src.index("def _find_door_by_eyes(")
    j3 = src.index("\ndef ", i3 + 10)
    seg3 = src[i3:j3]
    assert "_door_has_eyes(_ab" in seg3, "B3：低分锚点命中要几何眼确认"
