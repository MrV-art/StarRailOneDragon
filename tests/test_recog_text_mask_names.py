# -*- coding: utf-8 -*-
"""面具名识别集（第十五组，文字 3 类）：3 set / 16 样本 → 16/16。

真值=人眼过 contact sheet（debug/shots/mask_name_sheet.jpg）：
敷衍面具 / 操盘面具 / 斗士面具 + 噪声行「1/1」(none)。
样本来自 12 张 mask 页帧 MASK_LIST_BOX 的 OCR 行（debug/mask_scan.json）。

**发现**：`ui_flow.mask_candidates` 的 MASK_LIST_BOX x=0.206..0.296 太窄 ——
选了面具之后名字框变成「高亮宽条」、OCR 框中心跑到 x≈0.34 ⇒ 候选读不到（5 帧）→
生产走「兜底点中间位置」。已记待办。
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "mask_name"


def _T():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_sets_and_samples():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    assert {s["label"] for s in specs} == {"敷衍面具", "操盘面具", "斗士面具"}
    c = Counter(s["truth"] for s in samples)
    assert len(samples) == 16, len(samples)
    assert c["none"] == 2 and c["敷衍面具"] == 10, c


def test_confusion_all_correct():
    T = _T()
    rep = T.confusion(T.load_sets(SETS), T.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, T.format_report(rep)
    assert rep["correct"] == 16, rep["correct"]


def test_patterns_are_mask_names():
    T = _T()
    for s in T.load_sets(SETS):
        assert s["patterns"] == [s["label"]], s
