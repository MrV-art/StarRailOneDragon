# -*- coding: utf-8 -*-
"""UI 字形图标识别集（第十八组）：guide / planet_void，19 帧 19/19。

样本 = 3 帧有图标（guide=手机菜单帧 20261210-082458_menu.jpg；planet_void=指南页 2 帧）
+ 16 帧无图标（tests/data 其他帧）。detector 委托 `ui_icons.find_icon`（形状掩码、不吃底色）。
既有回归：tests/test_guide_planet_icon.py（planet_void 中心）与 case_corpus vision/found_at。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "ui_icon"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_sets_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"ui_icon_guide", "ui_icon_planet_void"}, sorted(specs)
    assert len(samples) == 19, len(samples)
    from collections import Counter

    c = Counter(s["truth"] for s in samples)
    assert c["ui_icon_guide"] == 1 and c["ui_icon_planet_void"] == 2 and c["none"] == 16, c


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 19, rep["correct"]


def test_detector_delegates_to_find_icon():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert "ui_icon_guide" in src and "ui_icon_planet_void" in src and "find_icon" in src
