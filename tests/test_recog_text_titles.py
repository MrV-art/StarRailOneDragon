# -*- coding: utf-8 -*-
"""选择页标题文字识别集（第六组）：5 类页面 + none，88 样本 88/88。

2026-12-18 作者：「继续做识别集」。对象 = 选择页的标题文字（选择祝福 / 选择你的奇迹 /
选择惊世奇迹 / 选择方程 / 选择奇物）。与 promp_text 同一套 recog_text（pattern + priority + confusion）。

真值 = **页面身份**（不是日志里的那个字符串）：
  · 「请选择方程」「选择方程」同页 → 归 选择方程；「请选择奇物」「选择奇物」同页 → 归 选择奇物；
  · 日志 选择页「愿力满盈」的帧（左上「愿力满盈」横幅 + 居中标题）→ 归 选择惊世奇迹。
  （原始日志标签保留在样本的 truth_raw 里。）
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "choice_title"


def _T():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_sets_and_samples_loaded():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    assert {s["label"] for s in specs} == {
        "选择祝福", "选择你的奇迹", "选择惊世奇迹", "选择方程", "选择奇物"}, sorted(s["label"] for s in specs)
    assert len(samples) == 88, len(samples)
    cnt = Counter(s["truth"] for s in samples)
    assert cnt["none"] == 8 and all(cnt[k] > 0 for k in ("选择祝福", "选择你的奇迹", "选择惊世奇迹",
                                                          "选择方程", "选择奇物")), cnt


def test_confusion_all_correct():
    T = _T()
    specs = T.load_sets(SETS)
    samples = T.load_samples(SETS / "samples.json")
    rep = T.confusion(specs, samples)
    bad = [r for r in rep["rows"] if r["truth"] != (r["pred"] or "none")]
    assert not bad, T.format_report(rep)
    assert rep.get("correct") == 88, rep.get("correct")


def test_synonyms_merged_same_page():
    """同页两种写法（请选择方程/选择方程）都进同一类；列表里有 patterns 两种。"""
    T = _T()
    by = {s["label"]: s for s in T.load_sets(SETS)}
    assert set(by["选择方程"]["patterns"]) == {"请选择方程", "选择方程"}
    assert set(by["选择奇物"]["patterns"]) == {"请选择奇物", "选择奇物"}
    # 愿力满盈 的帧归 选择惊世奇迹（页面身份）
    samples = T.load_samples(SETS / "samples.json")
    fy = [s for s in samples if s.get("truth_raw") == "愿力满盈"]
    assert fy and all(s["truth"] == "选择惊世奇迹" for s in fy), fy[:2]
