# -*- coding: utf-8 -*-
"""事件标题牌识别集（第十二组）：46 帧（22 正 / 24 负）→ 46/46。

真值：日志「标题牌=N」（N>0 为正）；人眼过 contact sheet
（debug/shots/event_title_sheet_pos.jpg / _neg.jpg）确认正样本顶部有浮空标题
（「冥界航行」「一抹色彩」…），负样本没有。

★ 2026-12-20（作者裁定 A）：生产 `_find_event_titles(bgr, boxes)` 改「画框锚定 + 黑底 21∪40 并集」：
  · 传 boxes 时只留「x 在某框 x 范围、y 在某框顶边之上」的候选；
  · 同时跑 mx<21 与 mx<40 两档并集；
  · 没 boxes 时回退旧行为（只 21 档、不筛）。
上线前：44/46（0096/0137 深蓝背景漏检）→ 上线后 46/46。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = _ROOT / "tests" / "data" / "sets" / "event_title"
FRAMES = _ROOT / "tests" / "data" / "event_title" / "frames"
KNOWN_OLD_FNS = {"pos_01_0096_090200.jpg", "pos_04_0137_100908.jpg"}


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def _read(name):
    import cv2

    return cv2.imread(str(FRAMES / name))


def test_set_and_samples_loaded():
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    assert set(specs) == {"event_title"}
    assert len(samples) == 46, len(samples)
    pos = [x for x in samples if x["truth"] == "event_title"]
    neg = [x for x in samples if x["truth"] == "none"]
    assert len(pos) == 22 and len(neg) == 24, (len(pos), len(neg))


def test_confusion_all_correct():
    """画框锚定 + 21∪40 后：原 2 张漏检（0096/0137）也检出 → 46/46。"""
    S = _RS()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SETS / "samples.json")
    rep = S.confusion(specs, samples)
    bad = {Path(r["file"]).name for r in rep["rows"] if (r["pred"] or "none") != r["truth"]}
    assert rep["correct"] == 46, (rep["correct"], sorted(bad))
    assert not bad, bad


def test_box_anchor_catches_old_fns_and_no_boxes_falls_back_to_old():
    """画框锚定能把 0096 检出；**不给 boxes** 时必须回退旧行为（只 21 档）→ 仍漏。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    for name in sorted(KNOWN_OLD_FNS):
        img = _read(name)
        assert img is not None, name
        boxes = ET.find_event_boxes(img, kind="in_run")
        assert boxes, f"{name} 应该有事件画框"
        assert R._find_event_titles(bgr=img, boxes=boxes), f"{name} 画框锚定后必须检出"
        assert R._find_event_titles(bgr=img, boxes=[]) == [], f"{name} 无框回退旧行为应仍漏（只 21 档）"
        assert R._find_event_titles(bgr=img) == [], f"{name} boxes=None 也应回退旧行为"


def test_detector_delegates_to_find_event_titles():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    assert '"event_title"' in src
    assert "_find_event_titles" in src, "检测器必须委托生产 `_find_event_titles`"
    assert "find_event_boxes" in src, "检测器要按生产口径传画框 boxes"
