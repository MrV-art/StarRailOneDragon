# -*- coding: utf-8 -*-
"""选择页卡面文字识别集（第八组）：命途 choice_path（10 类）+ 卡名 choice_name（81 类）。

数据源：选择页诊断帧 diag_card1_* 的 OCR 行（`debug/choice_card_scan.json`，40 帧采样）。
真值 = 画面上的文字（OCR 自身，无独立真值）；量的是「读法一致性 / 噪声行会不会误命中」。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets"
PATHS = ["欢愉", "记忆", "巡猎", "毁灭", "繁育", "虚无", "智识", "同谐", "存护", "丰饶"]


def _T():
    from sr_od.app.div_uni.m7a_port import recog_text

    return recog_text


def test_path_sets_and_samples():
    T = _T()
    d = SETS / "choice_path"
    specs = T.load_sets(d)
    samples = T.load_samples(d / "samples.json")
    assert [s["label"] for s in specs] == PATHS or {s["label"] for s in specs} == set(PATHS)
    assert len(samples) >= 50, len(samples)
    assert any(s["truth"] == "none" for s in samples), "要有 none 样本（描述折行溢出）"


def test_name_sets_and_samples():
    T = _T()
    d = SETS / "choice_name"
    specs = T.load_sets(d)
    samples = T.load_samples(d / "samples.json")
    assert len(specs) >= 80, len(specs)
    assert len(samples) >= 110, len(samples)
    by_label = {s["label"]: s for s in specs}
    # 一张卡两种写法（官方是「冢」，OCR 也读成过「家」）应合到同一类
    merged = by_label["枯坟野冢俏佳人"]
    assert "枯坟野家俏佳人" in merged["patterns"]


def test_confusion_all_correct_for_both_groups():
    T = _T()
    for name in ("choice_path", "choice_name"):
        d = SETS / name
        rep = T.confusion(T.load_sets(d), T.load_samples(d / "samples.json"))
        bad = [r for r in rep["rows"] if r["truth"] != (r["pred"] or "none")]
        assert not bad, (name, bad[:3])
        assert rep.get("correct") == rep.get("total"), name


def test_patterns_do_not_collide_between_classes():
    """类间 pattern 不得相同（否则 priority 谁先谁赢，混淆矩阵骗人）。"""
    T = _T()
    for name in ("choice_path", "choice_name"):
        specs = T.load_sets(SETS / name)
        seen = {}
        for s in specs:
            for p in s["patterns"]:
                assert p not in seen, "%s 的 pattern %r 同时属于 %r 与 %r" % (name, p, seen.get(p), s["label"])
                seen[p] = s["label"]
