# -*- coding: utf-8 -*-
"""选择页卡面标记识别集（第十三组）：56 张卡裁片 = badge 6 / green 26 / none 24，56/56。

真值=人眼过 contact sheet（debug/shots/choice_mark_{badge,green,none}_sheet.jpg）：
badge 组右上角有圆书徽章（图鉴未收集）、green 组有绿色圆环、none 组都没有。
detector 输入=整张卡裁片，rect=(0,0,w,h)（MARK_ROI 本来就是相对卡的）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "choice_mark"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_two_sets_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"choice_badge", "choice_green"}, sorted(specs)
    from collections import Counter

    c = Counter(x["truth"] for x in samples)
    assert c["choice_badge"] == 6, c
    assert c["choice_green"] == 26, c
    assert c["none"] == 24, c


def test_confusion_all_correct():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    rep = S.confusion(specs, samples)
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 56, rep["correct"]


def test_detector_delegates_to_mark_tier_and_green_ratio():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert '"choice_badge"' in src and '"choice_green"' in src
    assert "mark_tier" in src and "green_ratio" in src
