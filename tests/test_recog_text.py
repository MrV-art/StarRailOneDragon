# -*- coding: utf-8 -*-
"""文字类识别集（F 提示标签）：模式集 + 混淆矩阵回归。

2026-12-18 第三类识别集：set = 一组 OCR 模式；样本 = 62 张 F 提示裁剪（人眼核对过
debug/prompt_crops/sheet.jpg）+ OCR 文本。回归断言「62/62 不混淆」（2026-12-18 晚间从全部 cont_run*.log 采 F 提示 + 人眼核对 contact sheet 扩样：29 → 62）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _RT():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_sets_cover_expected_labels():
    RT = _RT()
    specs = RT.load_sets()
    labels = [s["label"] for s in specs]
    assert labels == ["随意门", "混沌药箱", "事件", "阮·梅", "造物调试台", "调查"], labels
    for s in specs:
        assert s["kind"] == "text" and s["patterns"], s


def test_norm_unifies_dot_variants():
    RT = _RT()
    assert RT.norm_text("阮•梅") == RT.norm_text("阮･梅") == RT.norm_text("阮·梅") == "阮·梅"


def test_confusion_all_correct():
    RT = _RT()
    specs = RT.load_sets()
    samples = RT.load_samples()
    rep = RT.confusion(specs, samples)
    assert rep["total"] == 62, rep["total"]
    assert rep["correct"] == rep["total"], RT.format_report(rep)
    for row in rep["rows"]:
        assert row["truth"] == row["pred"], row


def test_priority_event_needs_exact_pattern():
    """「事件」不能把「造物调试台」这种不含「事件」的字串误中（pattern 匹配是包含）。"""
    RT = _RT()
    specs = RT.load_sets()
    c = RT.classify(["造物调试台"], specs)
    assert c["label"] == "造物调试台", c
    c2 = RT.classify([], specs)
    assert c2["label"] is None
