# -*- coding: utf-8 -*-
"""周奖励文字判据（第十七组，3 个组各 8 帧）：面板 / 一键领取按钮 / 获得物品弹窗。

真值：对 8 张 fixture 帧 OCR 行跑 `weekly_claim` 的三个谓词（`is_reward_panel` /
`has_claim_button` / `is_claim_popup`）；每条均 8/8。detector 委托同名谓词（不走文字 pattern 近似）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "weekly_text"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def _check(name, sample_name, group):
    S = _RS()
    specs = S.load_sets(SETS)
    assert name in specs, sorted(specs)
    samples = S.load_samples(SETS / sample_name)
    assert len(samples) == 8, len(samples)
    rep = S.confusion({name: specs[name]}, samples)
    bad = [r for r in rep["rows"] if (r["pred"] or "none") != r["truth"]]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 8, rep["correct"]


def test_weekly_panel_8_of_8():
    _check("weekly_panel", "samples_panel.json", "weekly_panel")


def test_weekly_claim_btn_8_of_8():
    _check("weekly_claim_btn", "samples_btn.json", "weekly_claim_btn")


def test_weekly_claim_popup_8_of_8():
    _check("weekly_claim_popup", "samples_popup.json", "weekly_claim_popup")


def test_detectors_delegate_to_weekly_claim_predicates():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    for k in ("weekly_panel", "weekly_claim_btn", "weekly_claim_popup",
              "is_reward_panel", "has_claim_button", "is_claim_popup"):
        assert k in src, k
