# -*- coding: utf-8 -*-
"""「未见图鉴」黄书圆标识别集（第十六组）：20 帧 = 6 有 / 14 无，20/20。

真值：fixture `badge_book_frame.jpg`（三选一 2 枚，人眼核过）+ 80 张选卡帧里
`badges.find_badges` 报有的 5 帧（= `choice_mark` 里 6 张 badge 卡的同一批帧）与无标的 14 帧抽样。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "badge_book"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"badge_book"}, sorted(specs)
    assert len(samples) == 20, len(samples)
    assert sum(1 for x in samples if x["truth"] == "badge_book") == 6
    assert sum(1 for x in samples if x["truth"] == "none") == 14


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 20, rep["correct"]


def test_detector_delegates_to_find_badges():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert '"badge_book"' in src and "find_badges" in src
