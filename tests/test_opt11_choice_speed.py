# -*- coding: utf-8 -*-
"""优化 11（2026-12-30）：选择页 20 s/页 的三处削减。

1) `_left_choice`：确认后**换了新页**时提前返回 "choice_new_page" —— 原来要轮询满 4 s
   （detect_state 每次整屏 OCR ~2.5s × 8 次 ≈ 20s 空转）才去比页面身份；
   现在用 detect_state 同一帧的 OCR rows 算页面签名（零额外 OCR），与原页签名一比，换了立刻返回。
2) `_find_button_text_frame`：找「确认/确定」只 OCR **底部带**（按钮所在，1920 宽），不再整屏 OCR。
3) 确认后等待 `click_phys(settle=1.8)` + `_choice_confirm_diag(after_click, wait=1.0)` → 1.0 + 0.5。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

UI_FLOW = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py"


def test_source_guards_opt11():
    src = UI_FLOW.read_text(encoding="utf-8")
    assert "def _left_choice(seconds: float = 4.0, page_frame=None) -> str:" in src
    assert 'return "choice_new_page"' in src
    assert src.count("st = _left_choice(4.0, page_frame)") == 3
    assert src.count('if st == "choice_new_page":') == 3
    assert "_R_lt._OBS.get(\"rows\")" in src or "_R_lt._OBS.get('rows')" in src
    assert "settle=1.0)" in src and "settle=1.8)" not in src
    assert "DU.click_phys(int(hit[0]), int(hit[1]), settle=1.0)" in src


def test_find_button_text_frame_only_ocr_bottom_band(monkeypatch):
    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import ui_flow

    frame = np.zeros((2160, 3840, 3), dtype=np.uint8)
    seen = {}

    class _FakeOcr:
        def recognize(self, img):
            seen["shape"] = img.shape
            # 缩到 1920 宽后底部带 = (270, 1920)；给一个"确认"框
            box = [[950, 90], [970, 90], [970, 110], [950, 110]]
            return [[box, ("确认", 0.99)]]

    monkeypatch.setattr(R, "_frame_grab", lambda: frame)
    monkeypatch.setattr(auto, "_ocr", _FakeOcr())

    hit = ui_flow._find_button_text_frame(("确认", "确定"), 0.75)
    assert seen["shape"] == (270, 1920, 3), f"应只 OCR 底部带（缩 1920 宽），实际 {seen['shape']}"
    assert hit == (1920, 1820), f"坐标换算错：{hit}"
