# -*- coding: utf-8 -*-
"""事件标题牌识别集（第十二组）：46 帧（22 正 / 24 负）→ 44/46。

真值：日志「标题牌=N」（N>0 为正）；人眼过 contact sheet
（debug/shots/event_title_sheet_pos.jpg / _neg.jpg）确认正样本顶部有浮空标题
（「冥界航行」「一抹色彩」…），负样本没有。

**已知 2 张生产漏检**（0096_090200 / 0137_100908）：画面上顶部「一抹色彩」可见，
但 `_find_event_titles` 的黑底白字判据（mask_zero: mx<21）不满足（背景是深蓝建筑而非纯黑）
→ 返回 []。已记待办（生产判据的已知 FN），本测试锁住现状。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "event_title"
KNOWN_FN = {"pos_01_0096_090200.jpg", "pos_04_0137_100908.jpg"}


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_samples_loaded():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"event_title"}
    assert len(samples) == 46, len(samples)
    pos = [x for x in samples if x["truth"] == "event_title"]
    neg = [x for x in samples if x["truth"] == "none"]
    assert len(pos) == 22 and len(neg) == 24, (len(pos), len(neg))


def test_confusion_current_44_of_46_and_known_fns():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    rep = S.confusion(specs, samples)
    bad = {Path(r["file"]).name for r in rep["rows"] if (r["pred"] or "none") != r["truth"]}
    assert rep["correct"] == 44, (rep["correct"], sorted(bad))
    assert bad == KNOWN_FN, bad


def test_detector_delegates_to_find_event_titles():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert '"event_title"' in src
    assert "_find_event_titles" in src, "检测器必须委托生产 `_find_event_titles`"
