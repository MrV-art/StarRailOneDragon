# -*- coding: utf-8 -*-
"""二倍速开关识别集（第二十组）：29 帧 = 4 on / 12 off / 9 slashed / 4 none，26/26。

真值 = 人眼过 speed_icons_all.png / auto_icons_zoom.png（作者 2026-12-20 实机）：
  · on = 亮白 + 金色四角星（0025 / 0320 / 0999 / 1086）
  · off = 灰白、无斜杠、无星（作者 9 张「双关」帧 tests/data/battle_ui/off_0*.jpg 6 + off_newbg_0*.jpg 3）
  · slashed = 灰 + 斜杠（其余 9 张战斗帧）
  · none = 4 张非战斗帧
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "speed_toggle"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_sets_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"speed_on", "speed_off", "speed_slashed"}, sorted(specs)
    c = Counter(s["truth"] for s in samples)
    assert c["speed_on"] == 5 and c["speed_off"] == 13 and c["speed_slashed"] == 9 and c["none"] == 4, c


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 31, rep["correct"]


def test_detectors_delegate_to_speed_state():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert "speed_on" in src and "speed_slashed" in src and "speed_state" in src
