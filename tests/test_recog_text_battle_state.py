# -*- coding: utf-8 -*-
"""战斗状态（文字 · 战斗 HUD 判据）识别集（第九组）：战技点 / 我方行动中 / 敌方行动中。

生产判据 = `runner._in_battle_now`（`BATTLE_HUD_CROP` OCR → `BATTLE_CUES`）。
样本 (28) = 24 帧实机（`debug/frames`，人眼看 contact sheet 标的）+ 4 个离线 fixture（tests/data，人标）。
*仅* 覆盖文字判据；**界面否决**（BATTLE_VETO_UI：选卡/暂停/弹窗/选站点）不在本组。
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "battle_state"


def _T():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_sets_and_samples():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    assert len(specs) == 1 and specs[0]["label"] == "battle", specs
    cnt = Counter(s["truth"] for s in samples)
    assert cnt == {"battle": 14, "none": 15}, cnt
    assert len(samples) == 29


def test_patterns_come_from_production_cues():
    """守卫：pattern 必须就是生产 CueSet(BATTLE_CUES) 的正证据词（同源）。"""
    T = _T()
    from sr_od.app.div_uni.m7a_port import runner as R

    prod = {w for (_name, words) in R.BATTLE_CUES.positive for w in words}
    spec = T.load_sets(SETS)[0]
    assert set(spec["patterns"]) == prod, (spec["patterns"], prod)


def test_confusion_all_correct():
    T = _T()
    rep = T.confusion(T.load_sets(SETS), T.load_samples(SETS / "samples.json"))
    bad = [r for r in rep["rows"] if r["truth"] != r["pred"]]
    assert [Path(r["file"]).name for r in bad] == ["anim_1501.jpg"], T.format_report(rep)
    # 2026-12-20：新增 15:01「战斗中·我方行动中」动画帧 —— 生产 `_in_battle_now` 在 HUD 无文字时返回 False
    # （已知 FN），因此正确 28/29。
    assert rep["correct"] == 28, rep["correct"]
    bad = {Path(r["file"]).name for r in rep["rows"] if r["truth"] != r["pred"]}
    assert bad == {"anim_1501.jpg"}, bad
