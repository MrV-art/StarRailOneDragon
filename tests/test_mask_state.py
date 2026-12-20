# -*- coding: utf-8 -*-
"""回家面子（欢愉假面 · 选择一张面具）状态回归（2026-12-15，作者裁决 C）。

实机：开局/新一局第一屏是「差分宇宙 · 欢愉假面 · 选择一张面具」。
- `screen.is_in_run()` 凭左上「差分宇宙」标题返回 True ⇒ detect_state 曾把它判成 in_run；
- `_screen_kind` 返回 unknown（CHOICE_TITLES 没有它）⇒ 单步/返回大世界在这里循环 ESC。

处理（照 M7A `divergent_universe.process_mask`）：
  左侧列 crop 里读「…面具」名字 → 点**第一个** → 详情面板出现「确定」→ 点「确定」
  → 「点击空白处关闭」弹窗（popup_close）。
  一个名字都读不到 → 点中间那张固定位置（M7A mask_positions[1]）。
  C：候选与选中的名字写进日志 + decision（先攒数据，以后定优先级表）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
FIX = ROOT / "tests" / "data" / "mask_select__选择一张面具.jpg"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _F():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def _rows():
    img = cv2.imdecode(np.fromfile(str(FIX), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None, f"读不到用例图 {FIX}"
    return _R()._ocr_frame_norm(bgr=img), img


def test_screen_kind_mask_on_fixture():
    _r, img = _rows()
    assert _R()._screen_kind(bgr=img) == "mask"


def test_classify_mask_from_text():
    _r, img = _rows()
    rows = _R()._ocr_frame_norm(bgr=img)
    j = "".join(t for t, _x, _y in rows)
    assert _F().classify(j) == "mask"


def test_mask_candidates_sorted_by_y_and_in_box():
    F = _F()
    rows = [
        ("选择一张面具", 0.50, 0.55),
        ("敷衍面具", 0.25, 0.83),
        ("惊喜面具", 0.25, 0.70),
        ("不是面具", 0.60, 0.80),      # 不在框内
        ("面具", 0.25, 0.80),           # len<=2，太短
    ]
    cands = F.mask_candidates(rows)
    assert [c[0] for c in cands] == ["惊喜面具", "敷衍面具"]




def test_selected_state_name_at_x034_is_still_a_candidate():
    """2026-12-20：选中态名字高亮宽条、OCR 框中心 x≈0.34（未选 0.251）→ 必须在框内。"""
    F = _F()
    rows = [("敷衍面具", 0.341, 0.825), ("操盘面具", 0.341, 0.553), ("1/1", 0.188, 0.876)]
    cands = F.mask_candidates(rows)
    assert [c[0] for c in cands] == ["操盘面具", "敷衍面具"]


def test_exit_table_has_mask_row_and_action():
    F = _F()
    row = next((r for r in F.EXIT if r[0] == "mask"), None)
    assert row is not None, "EXIT 表必须登记 mask"
    assert row[2] == ("pick_mask",)
    assert row[3] == "choice"
    src = Path(F.__file__).read_text(encoding="utf-8")
    assert 'if kind == "pick_mask":' in src, "pick_mask 动作必须在 ui_flow"
    assert "mask_candidates(" in src


def test_detect_state_checks_mask_before_in_run():
    src = Path(_F().__file__).read_text(encoding="utf-8")
    i = src.index("def detect_state")
    body = src[i:i + 1800]
    assert body.index("MASK_KEYS") < body.index("if screen.is_in_run():"), \
        "mask 必须在 in_run 之前判（左上「差分宇宙」会让 is_in_run 先命中）"


def test_step_dispatches_mask():
    src = Path(_R().__file__).read_text(encoding="utf-8")
    assert 'if kind == "mask":' in src, "单步必须有 mask 分支"
    assert 'ui_flow as _UF_mk' in src
    assert '("pick_mask",)' in src
