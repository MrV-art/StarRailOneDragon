# -*- coding: utf-8 -*-
"""2026-12-21（run44）：SEARCH 近门找不到门 → F 提示兜底。

证据：run44 13:00~13:03 转 720° 找不到门 → 重置 ESC 无效 → BLOCKED → 再 SEARCH 循环；
帧 0319/0320（10:25:45/10:26:01）：门宽 726→1281，`_find_door_by_templates` 在 0320 只有
0.373 <0.50（近门占半屏模板不认），但同一帧 `_ocr_crop_rows(frame, PROMPT_BAND_CROP)` 读到
「随意门」（0.6s）；眼睛法 1.5s 也能得框。
修：SEARCH 每步模板不中 → 提示带 crop OCR（~0.5s/步）→ 见「随意门」不居中直接按 F
（近门居中会超时，run43 45/61 步就是）→ 面板链 + 验阶段 → 返回哨兵 "PROMPT_PASSED"。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
SRC = _HERE.parent / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(_HERE.parent / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def _search_block() -> str:
    s = _src()
    i = s.index("def _search_two_rounds():")
    return s[i:i + 3800]


def test_search_falls_back_to_prompt_when_template_misses():
    b = _search_block()
    assert "PROMPT_BAND_CROP" in b, "模板不中时必须读提示带（便宜）"
    assert "search_prompt_hit" in b
    assert "PROMPT_PASSED" in b
    assert "_is_random_door_label" in b, "仍用唯一门标签判据"


def test_prompt_hit_presses_f_directly_without_centering():
    b = _search_block()
    i_lab = b.index("if _labp:")
    i_end = b.index("if box is not None:", i_lab)
    seg = b[i_lab:i_end]
    assert "_press_f_series(None, label_hint=_labp)" in seg
    assert "_handle_panels_until_stage()" in seg
    assert "过门成功（SEARCH 提示路径）" in seg
    # 不许在提示路径里做居中（近门居中会超时）
    assert "_center_and_pass" not in seg


def test_caller_handles_prompt_passed_sentinel():
    s = _src()
    i = s.index('if box == "PROMPT_PASSED":')
    seg = s[i:i + 200]
    assert '_terminal("EXIT_PASSED", True)' in seg
