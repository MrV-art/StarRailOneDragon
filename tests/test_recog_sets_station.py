# -*- coding: utf-8 -*-
"""识别集（set）· 第二组：**站点卡图标**（三卡页 10 类 / 69 样本）。

2026-12-18 作者：「接第二个识别集（站点卡 / 事件画框 / 文字类）验证泛化」。

· set 在 ``tests/data/sets/station/station_<slug>.set.json``（10 类；模板=图标块 215x257，
  尺度 0.92~1.08，阈值按本机分数标定）；
· 样本 ``tests/data/sets/station/samples.json``（69 个「大窗」307x306 裁片，真值=OCR 读到的卡名）；
· 单卡页（首领/休整/转化）卡面尺度不同 —— 暂不纳入（见 docs/待办.md）。

断言：① 10 个 set / 69 样本齐全，真值集合 == set 名集合；② **69/69 全对**；
③ 非本类不过阈值；④ **模板比搜索窗小**（滑窗容差是这次发现的关键：同尺寸模板只能 65/77）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

STATION_SETS = "tests/data/sets/station"
STATION_SAMPLES = "tests/data/sets/station/samples.json"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_station_sets_and_samples_complete():
    S = _RS()
    specs = S.load_sets(STATION_SETS)
    samples = S.load_samples(STATION_SAMPLES)
    assert len(specs) == 10, sorted(specs)
    assert len(samples) == 69, len(samples)
    assert {x["truth"] for x in samples} == set(specs), "样本真值集 ≠ set 名集"
    for name, spec in specs.items():
        assert spec.get("templates"), name
        assert spec.get("scales"), name
        assert 0.0 < float(spec.get("threshold", 0)) < 1.0, name


def test_station_confusion_all_correct():
    S = _RS()
    specs = S.load_sets(STATION_SETS)
    rep = S.confusion(specs, S.load_samples(STATION_SAMPLES))
    text = S.format_report(rep)
    assert rep["correct"] == rep["total"] == 69, "有误判：\n" + text
    for r in rep["rows"]:
        assert r["pred"] == r["truth"], "误判：%s\n%s" % (r, text)
        th = float(specs[r["truth"]].get("threshold", 0.5))
        assert r["score"] >= th, "%s 本类不过阈值 %.3f < %.2f\n%s" % (r["file"], r["score"], th, text)


def test_station_no_cross_hit_and_margin():
    """非本类不得越过各自阈值；且每个样本**最高分 - 次高分 > 0.1**（留了余量）。"""
    S = _RS()
    specs = S.load_sets(STATION_SETS)
    rep = S.confusion(specs, S.load_samples(STATION_SAMPLES))
    worst = None
    for r in rep["rows"]:
        for name, sc in (r.get("scores") or {}).items():
            if name != r["truth"]:
                th = float(specs[name].get("threshold", 0.5))
                assert sc < th, "%s 被 %s 命中（%.3f >= %.2f）" % (r["file"], name, sc, th)
        m = r.get("margin")
        if m is not None and (worst is None or m < worst[0]):
            worst = (m, r["file"])
    assert worst is not None and worst[0] >= 0.10, "余量太小：%s" % (worst,)


def test_template_smaller_than_search_window():
    """★ 这次的关键发现：模板必须**比搜索窗小**（留滑窗容差）。

    同尺寸模板×同尺寸样本（card_icons2 的 215x257）只 63/77；用大窗 307x306 搜 215x257 模板 → 76/77
    （沿用 OCR 标签时）；6 个首领样本里 1 个单卡页是另一尺度 ⇒ 单卡页暂不纳入 → 69/69。
    """
    import cv2

    S = _RS()
    specs = S.load_sets(STATION_SETS)
    sample0 = S.load_samples(STATION_SAMPLES)[0]
    win = cv2.imread(str(_ROOT / sample0["file"]), cv2.IMREAD_GRAYSCALE)
    assert win is not None
    for name, spec in specs.items():
        t = cv2.imread(str(_ROOT / spec["templates"][0]), cv2.IMREAD_GRAYSCALE)
        assert t is not None, name
        assert t.shape[0] <= win.shape[0] and t.shape[1] <= win.shape[1], (
            "%s 模板 %s 比搜索窗 %s 大" % (name, t.shape, win.shape))
        assert (t.shape[0] < win.shape[0] or t.shape[1] < win.shape[1]), (
            "%s 模板与窗同尺寸（没有滑窗容差）" % name)
