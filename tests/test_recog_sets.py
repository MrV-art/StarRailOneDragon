# -*- coding: utf-8 -*-
"""识别集（set）系统回归：**门 open / closed / none** 三个类的混淆矩阵。

2026-12-18 作者：「把识别某个东西做成可插的 —— 给定一组图片和参数作为一个 set，另一组也作为一个 set，
这样不仅识别门睁眼、门闭眼，也能方便地检验会不会把一个东西错误识别成另一个东西」。

第一刀：`tests/data/sets/door_open.set.json` + `door_closed.set.json` + `samples.json`（8 帧，人标真值）。
断言：① 每个 set 能被加载且参数齐全；② 8 个样本全部判对（真值=预测）；
③ 非本类的那个 set 不过阈值（互不命中）；④ 阈值有余量（最高分 - 次高分）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_sets_loaded_with_params():
    S = _RS()
    sets = S.load_sets()
    assert {"door_open", "door_closed"} <= set(sets), sets.keys()
    for name, spec in sets.items():
        if spec.get("kind") != "template":
            continue   # detector 类 set（第五组 event_frame_generic）没有 templates/scales
        assert spec.get("templates"), f"{name} 没有模板"
        assert spec.get("scales"), f"{name} 没有尺度表"
        th = float(spec.get("threshold", 0))
        assert 0.0 < th < 1.0, f"{name} 阈值异常：{th}"


def test_samples_cover_three_truths():
    S = _RS()
    samples = S.load_samples()
    assert {x["truth"] for x in samples} == {"door_open", "door_closed", "none"}
    assert len(samples) >= 6, "至少要有 3 类、每类若干样本"


def test_confusion_all_correct_and_no_cross_hit():
    S = _RS()
    specs = S.load_sets()
    samples = S.load_samples()
    rep = S.confusion(specs, samples)
    text = S.format_report(rep)
    assert rep["correct"] == rep["total"], "有误判：\n" + text
    for r in rep["rows"]:
        assert r["pred"] == r["truth"], "误判：%s\n%s" % (r, text)
        for name, sc in (r.get("scores") or {}).items():
            if name != r["truth"]:
                th = float(specs[name].get("threshold", 0.5))
                assert sc < th, "%s 被 %s 命中（%.3f >= %.2f）\n%s" % (r["file"], name, sc, th, text)
        if r["truth"] != "none":
            th = float(specs[r["truth"]].get("threshold", 0.5))
            assert r["score"] >= th, "%s 本类不过阈值\n%s" % (r["file"], text)
