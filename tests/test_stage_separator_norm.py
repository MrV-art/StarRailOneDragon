# -*- coding: utf-8 -*-
"""阶段行分隔符归一回归（2026-12-10 实机：OCR 把 - 读成 =）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

WANT = ("7", "13", "?", "战斗")
VARIANTS = [
    "(7/13)第二位面-战斗",     # 正常
    "(7/13)第二位面=战斗",     # 实机遇到的那种
    "(7/13)第二位面＝战斗",    # 全角等号
    "(7/13)第二位面—战斗",     # 破折号
    "(7/13)第二位面－战斗",    # 全角减号
    "(7/13)第二位面~战斗",     # 波浪
    "(7/13)第二位面～战斗",    # 全角波浪
]


@pytest.mark.parametrize("txt", VARIANTS, ids=[v[8:14] for v in VARIANTS])
def test_separator_variants_parse(txt):
    from sr_od.app.div_uni.m7a_port import runner as R

    got = R._parse_stage(R._norm_stage_text(txt))
    assert got == WANT, f"{txt!r} → {got}"


def test_progress_key_unchanged_across_variants():
    from sr_od.app.div_uni.m7a_port import runner as R

    keys = {R._progress_key(R._parse_stage(R._norm_stage_text(t))) for t in VARIANTS}
    assert keys == {("7", "13")}, f"进度键应完全一致，实际 {keys}"
