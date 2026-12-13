# -*- coding: utf-8 -*-
r"""控件按钮定位（多判据 + 唯一性）与闸门 ㉖ 的回归。

作者 2026-12-13：「不允许单纯的 OCR，要加区域大致范围、可分辨标志、相对位置」。

实测素材（`debug_shots` 目录）：
  · `ev_now2.png`     事件页按钮是「选择」（应定位成功）
  · `ev_after_f.png`  事件页按钮还是「▼」（应拒点）
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"),):
    if p not in sys.path:
        sys.path.insert(0, p)

SHOTS = Path("D:/_GAME_miHoYoAutomation/debug_shots")


def _cv2():
    return pytest.importorskip("cv2")


def _ul():
    from sr_od.app.div_uni.m7a_port import ui_locate

    return ui_locate


def _frame(name: str):
    cv2 = _cv2()
    f = SHOTS / name
    if not f.is_file():
        pytest.skip(f"缺帧：{name}")
    img = cv2.imread(str(f))
    assert img is not None
    return img


def test_roi_is_bottom_right():
    """① 区域判据：按钮区必须在右栏底部。"""
    x, y, w, h = _ul().EVENT_ACTION_ROI
    assert x >= 0.5 and y >= 0.5, "ROI 不在右栏底部"
    assert x + w <= 1.01 and y + h <= 1.01


def test_action_texts_cover_expected():
    """③ 文字判据要覆盖「选择」，且不能把正文常见词（如“如果”）列进去。"""
    ts = _ul().ACTION_TEXTS
    assert "选择" in ts and "确定" in ts
    assert not any(len(t) < 2 for t in ts), "单字太容易误命中"


def test_locate_succeeds_on_select_button():
    """真机帧：按钮「选择」⇒ 必须定位成功且证据齐全。"""
    r = _ul().locate_event_action(_frame("ev_now2.png"))
    assert r.ok, f"应定位成功，实际拒因：{r.reject}"
    assert r.x > 0 and r.y > 0
    joined = " ".join(r.evidence)
    assert "区域" in joined and "形状" in joined and "唯一性=1" in joined


def test_locate_refuses_on_arrow_button():
    """真机帧：按钮还是「▼」⇒ 必须**拒点**（不含文字/图标证据）。"""
    r = _ul().locate_event_action(_frame("ev_after_f.png"))
    assert not r.ok, f"▼ 帧不该被定位成按钮（证据={r.evidence}）"
    assert r.reject, "拒点必须给出拒因"


def test_locator_never_returns_point_without_evidence():
    """安全底线：任何 ok=True 都必须带齐 区域/形状/唯一性 三类证据。"""
    for name in ("ev_now2.png", "ev_after_f.png"):
        r = _ul().locate_event_action(_frame(name))
        if not r.ok:
            continue
        joined = " ".join(r.evidence)
        for key in ("区域", "形状", "唯一性"):
            assert key in joined, f"{name} 命中但缺证据 {key}"


def test_gate_registered_and_passes():
    """闸门 ㉖ 必须已注册且当前通过（棘轮基线一致）。"""
    cfg = (_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "bare-ocr" in cfg, "闸门 ㉖ 未注册"
    assert "bare_ocr_gate.py" in cfg
    out = subprocess.run([sys.executable, str(_ROOT / "tools/dbg/bare_ocr_gate.py")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert out.returncode == 0, f"闸门未通过：{out.stdout[-400:]}"


def test_baseline_file_exists_and_is_json():
    import json

    f = _ROOT / "tools/dev/bare_ocr_baseline.json"
    assert f.is_file(), "缺基线文件（闸门会把存量当新增）"
    data = json.loads(f.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and data, "基线内容为空"
