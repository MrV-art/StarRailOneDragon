# -*- coding: utf-8 -*-
"""自动战斗开关识别集（第十九组，2026-12-20 修正）：29 帧 = 13 on / 12 off / 4 none，26/26。

**修正 2026-12-20**：上一版把 8 张「模板分 <0.75」的战斗帧标成了 off 白色（真值=被测判据的输出，
循环论证；其实人眼一看都是金黄 on）。这次按作者实机素材更正真值：
  · 13 张战斗帧全部是「金黄 bowtie + 金色四角星」= on；
  · 9 张作者 2026-12-20 实机（二倍速+自动都关）= off（灰白、无星）=
    tests/data/battle_ui/off_0*.jpg（暗背景 6）+ off_newbg_0*.jpg（雪地亮背景 3，"
    "★ 亮背景上 IoU 会掉 → 判据改 NCC，见 test_battle_ui_states）；
  · 4 张非战斗帧 = none。
detector：auto_battle_on / auto_battle_off（委托 `battle_ui.auto_battle_state`）。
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


def test_sets_and_counts():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"auto_battle_on", "auto_battle_off"}, sorted(specs)
    c = Counter(s["truth"] for s in samples)
    assert c["auto_battle_on"] == 14 and c["auto_battle_off"] == 13 and c["none"] == 4, c


def test_confusion_all_correct():
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 31, rep["correct"]


def test_detector_delegates_to_battle_ui():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert "auto_battle_on" in src and "auto_battle_off" in src
    assert "auto_battle_state" in src
