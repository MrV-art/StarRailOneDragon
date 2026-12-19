# -*- coding: utf-8 -*-
"""识别集第十组：周奖励红点（`weekly_claim.unclaimed_tier_indexes`）—— 3 帧。

2026-12-19：对象 = 「积分奖励」页 10 张档位卡有没有未领红 `!`。
样本 3 帧（全未领 / 部分领取 / 已全领），来自 tests/data/weekly_claim/，真值人眼确认
（debug/shots/weekly_rows_sheet.png）。
**样本少**：只够验证「判据在这几种页面上对」，不够证明稳（要等下次领奖时再补帧）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "weekly_claim"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_samples_loaded():
    S = _RS()
    specs = S.load_sets(str(SETS))
    samples = S.load_samples(str(SETS / "samples.json"))
    assert set(specs) == {"weekly_unclaimed"}, specs.keys()
    assert specs["weekly_unclaimed"]["detector"] == "weekly_unclaimed"
    assert len(samples) == 3, len(samples)
    assert {"weekly_unclaimed", "none"} == {s["truth"] for s in samples}


def test_confusion_all_correct():
    S = _RS()
    specs = S.load_sets(str(SETS))
    samples = S.load_samples(str(SETS / "samples.json"))
    rep = S.confusion(specs, samples)
    bad = [r for r in rep["rows"] if r["truth"] != r["pred"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 3, rep["correct"]


def test_partial_frame_reports_only_tier0():
    """部分帧（12-17 19:18 沉浸器满、一键领取跳过 1800 档）→ 只报 0 号档。"""
    from sr_od.app.div_uni.m7a_port import weekly_claim as W

    import cv2

    img = cv2.imread(str(_ROOT / "tests" / "data" / "weekly_claim" / "weekly_panel_partial_1718.png"))
    assert img is not None
    assert W.unclaimed_tier_indexes(frame=img) == [0]
