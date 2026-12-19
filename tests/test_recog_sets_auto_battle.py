# -*- coding: utf-8 -*-
"""自动战斗开关识别集（第十九组）：17 帧 = 5 on / 12 none（8 off 白色 + 4 非战斗），17/17。

真值：人眼过 contact sheet（debug/shots/battle_toggle_sheet.jpg）——
战斗帧右上角「自动战斗」图标 **金黄**=on（4 实机 + battle_ult_animation fixture），**白色**=off（8 实机）。
detector 委托 `battle_ui.auto_battle_state` == "on"；off 帧它返回 unknown（阈值 0.75，实测 off 最高 0.73、
on 最低 0.76 —— 余量很薄，记文档/待办）。
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "auto_battle"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"auto_battle_on"}, sorted(specs)
    c = Counter(s["truth"] for s in samples)
    assert c["auto_battle_on"] == 5 and c["none"] == 12, c


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 17, rep["correct"]


def test_detector_delegates_to_battle_ui():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert "auto_battle_on" in src and "auto_battle_state" in src
