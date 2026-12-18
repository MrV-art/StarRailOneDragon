# -*- coding: utf-8 -*-
"""站点卡名字（文字）识别集（第七组）：13 个站点名，156 样本（126 图标真值 + 30 none）。

真值来自**站点卡图标分类**（图像判据，与文字判据独立）。
「转化 / 首领 / 休整」单卡页图标集未覆盖 → 没有独立真值，暂不纳入。
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "station_name"


def _T():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_sets_and_samples_loaded():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    from sr_od.app.div_uni.m7a_port import station_policy as SP

    assert {s["label"] for s in specs} == set(SP.ALL_STATIONS)
    assert len(samples) >= 150, len(samples)
    cnt = Counter(s["truth"] for s in samples)
    assert cnt["none"] == 30, cnt
    assert all(cnt[k] > 0 for k in ("战斗", "商店", "事件", "异常", "铸造")), cnt


def test_confusion_all_correct():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    rep = T.confusion(specs, samples)
    bad = [r for r in rep["rows"] if r["truth"] != (r["pred"] or "none")]
    assert not bad, T.format_report(rep)
    assert rep.get("correct") == len(samples), rep.get("correct")


def test_patterns_are_station_names_only():
    """守卫：pattern 只能是站点名（防止「等级」这种卡面字段被抓成类）。"""
    T = _T()
    from sr_od.app.div_uni.m7a_port import station_policy as SP

    for s in T.load_sets(SETS):
        assert all(p in SP.ALL_STATIONS for p in s["patterns"]), s["patterns"]
