# -*- coding: utf-8 -*-
"""事件选项药丸识别集（第十四组）：25 帧 = 17 有药丸 / 8 无，25/25。

真值：扫描日志「事件页是**选项页**」配帧跑 `find_confirm_pill` 得候选，人眼过 contact sheet
（debug/shots/event_pill_scan_sheet.jpg）确认：PILL 组右下都有白色「确定」药丸；
none 组是没有药丸的选项页（还没选选项）/文字页（只有 ▼ 翻页箭）。另加 tests/data 的
event_option_selected / event_option_page_none fixture 和 debug/shots 的 3 张旧探针帧。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "event_pill"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"event_pill"}, sorted(specs)
    assert len(samples) == 25, len(samples)
    assert sum(1 for x in samples if x["truth"] == "event_pill") == 17
    assert sum(1 for x in samples if x["truth"] == "none") == 8


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 25, rep["correct"]


def test_detector_delegates_to_find_confirm_pill():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert '"event_pill"' in src and "find_confirm_pill" in src
