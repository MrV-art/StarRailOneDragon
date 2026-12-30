# -*- coding: utf-8 -*-
"""性能 A/B/C（2026-12-16 作者：「做」）。

三处都不改判据，只减少重复计算（实测：4K 实机帧，见 docs/实测-OCR耗时与ROI快判.md）：
  A. `_door_lock_state`：删掉对 `_find_door_by_eyes` 的**第二次**调用
     （同一帧同一函数结果已知 = None；无门帧 11~12s → 6.3~6.5s，省 5.7s）
  B. `_in_battle_now`：全屏 OCR（3.4~5.8s）→ 只对 HUD 那块（0.55~1.0 × 0.75~1.0）crop OCR（0.6s）
  C. `_stage_text_from_frame`：按帧对象身份缓存（同帧第二次 0.00s）
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

RUN = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _func_body(src: str, name: str) -> str:
    i = src.index("def %s(" % name)
    j = src.index("\ndef ", i + 1)
    return src[i:j]


def test_d2_anchor_has_half_res_prescan():
    """D2'（2026-12-16 作者 D2）：锚点兜底也走「半分辨率预扫 → 近并列档 4K 精扫」。

    兜底原来在 4K 上全扫 27 档（实测 4.2s）；现在先 1/2 分辨率扫 27 档（~0.84s），
    再对「预扫分 ≥ max(0.45×0.85, 0.95×最高)」的档位（最多 6 档）回 4K 精扫。
    注意不能只取「第一名 ±1」——turn_move_only 的真门眼档排第 3（0.756 vs 第一名 0.772）会丢门。
    """
    src = RUN.read_text(encoding="utf-8")
    body = _func_body(src, "_find_door_by_eye_anchor")
    assert "gray_half" in body and "EYE_ANCHOR_MIN * 0.85" in body
    assert "for base in EYE_SCALES:" not in body, "锚点又回 4K 全 27 档扫了（4.2s）"
    assert "_pre_best * 0.95" in body, "候选档位退化成只看预扫第一名（斜视角会丢门）"


def test_d2_anchor_tilt_frames_still_hit():
    """D2' 行为：斜视角回归帧必须仍由**锚点兜底**命中（pi_result / turn_move_only）。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    for name in ("pi_result.png", "turn_move_only.png"):
        p = ROOT / "debug" / "shots" / name
        if not p.is_file():
            continue
        img = cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        box, _ed, score = R._find_door_by_eye_anchor(bgr=img)
        assert box is not None, f"{name} 斜视角锚点兜底丢失（半分辨率预扫改了档位？）"
        assert score >= 0.6, f"{name} 锚点分掉太多：{score}"


def test_a_door_lock_state_calls_find_door_by_eyes_once():
    """A：`_door_lock_state` 里 `_find_door_by_eyes` 只许调一次（删掉重复调用，防被加回来）。"""
    body = _func_body(RUN.read_text(encoding="utf-8"), "_door_lock_state")
    assert body.count("_find_door_by_eyes(") == 1, "重复调用又回来了（无门帧每步白花 5.7s）"


def test_b_in_battle_now_uses_hud_crop():
    """B：`_in_battle_now` 走 crop OCR（HUD 并集），且保留「_ocr_frame_norm 被替换时照旧」的分支。"""
    src = RUN.read_text(encoding="utf-8")
    # ★ 2026-12-30（优化 8）：crop OCR 主体搬到 `_in_battle_now_uncached`；`_in_battle_now` 是按帧缓存的外壳
    body = _func_body(src, "_in_battle_now_uncached")
    assert "BATTLE_HUD_CROP" in body and "_ocr_crop_rows(" in body
    wrap = _func_body(src, "_in_battle_now")
    assert "_ocr_frame_norm is not _OCR_FRAME_NORM_ORIG" in wrap
    assert "_in_battle_now_uncached()" in wrap
    assert "BATTLE_HUD_CROP = (0.55, 0.75, 0.45, 0.25)" in src


def test_b_in_battle_now_reads_anchor_from_crop(monkeypatch):
    """B 行为：HUD crop 读到「我方行动中」⇒ True（decode 到 detect_state 否决为 in_run）。"""
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R, ui_flow

    img = np.zeros((2160, 3840, 3), dtype=np.uint8)
    monkeypatch.setattr(R, "_frame_grab", lambda: img)
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda bgr, crop, **k: [("我方行动中", 0.93, 0.92)])
    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    assert R._in_battle_now() is True


def test_b_in_battle_now_falls_back_when_rows_injected(monkeypatch):
    """B：`_ocr_frame_norm` 被替换（单测注入 rows）时照旧走它（否则仿真用例全废）。"""
    from sr_od.app.div_uni.m7a_port import runner as R, ui_flow

    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: [("我方行动中", 0.93, 0.92)])
    monkeypatch.setattr(R, "_frame_grab", lambda: None)
    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    assert R._in_battle_now() is True


def test_c_stage_text_from_frame_cached_by_identity(monkeypatch):
    """C：同一帧第二次不重做 OCR（缓存按帧对象身份）。"""
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_compat import auto

    calls = []

    class _Ocr:
        def recognize(self, _img):
            calls.append(1)
            return [([[0, 0], [1, 0], [1, 1], [0, 1]], ("(1/13)第一位面-战斗", 0.9))]

    monkeypatch.setattr(auto, "_ocr", _Ocr())
    img = np.zeros((2160, 3840, 3), dtype=np.uint8)
    R._STAGE_FRAME_CACHE[0] = None
    a = R._stage_text_from_frame(img)
    b = R._stage_text_from_frame(img)
    assert a == b and "(1/13)" in a
    assert len(calls) == 1, "同帧应只 OCR 一次"
    # 新帧（不同对象）必须重新读
    img2 = img.copy()
    R._stage_text_from_frame(img2)
    assert len(calls) == 2


def test_c_obs_invalidate_clears_stage_cache():
    """C：发过输入（`_obs_invalidate`）⇒ 阶段缓存也要作废。"""
    src = RUN.read_text(encoding="utf-8")
    i = src.index("def _obs_invalidate(")
    body = src[i:i + 500]
    assert "_STAGE_FRAME_CACHE" in body
