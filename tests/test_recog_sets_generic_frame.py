# -*- coding: utf-8 -*-
"""第五类识别集：**通用画框**（kind=detector → 生产 event_templates.find_event_boxes）。

2026-12-18 作者：「做通用画框检测（边框/骨架认所有画框，而不是按单幅画）」。
结论：生产**已有**通用画框检测（YOLO 画框检测 + 材质校验，`event_templates.find_event_boxes`），
不依赖「是哪幅画」；本组=把它包成 set 用混淆矩阵盯住（8 正 / 9 负，17/17）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

SET = ROOT / "tests" / "data" / "sets" / "event_frame_generic.set.json"
SAMPLES = "tests/data/sets/event_frame_samples.json"


def _S():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_generic_frame_set_is_detector_kind():
    spec = json.loads(SET.read_text(encoding="utf-8"))
    assert spec["kind"] == "detector" and spec["detector"] == "event_frame", spec
    assert spec["threshold"] == 0.5
    assert len(spec["positives"]) == 8 and len(spec["negatives"]) == 9


def test_generic_frame_confusion_all_correct():
    S = _S()
    spec = json.loads(SET.read_text(encoding="utf-8"))
    rep = S.confusion({"event_frame": spec}, S.load_samples(SAMPLES))
    assert rep["total"] == 17, rep["total"]
    assert rep["correct"] == rep["total"], S.format_report(rep)
    for row in rep["rows"]:
        assert row["truth"] == row["pred"], row


def test_detector_gate_rejects_non_in_run_kind():
    """`find_event_boxes(kind=...)` 的界面域闸门：非 in_run ⇒ 直接空（防详情页/暂停面板误报）。"""
    pytest.importorskip("cv2")
    cv2 = pytest.importorskip("cv2")
    import numpy as _np

    from sr_od.app.div_uni.m7a_port import event_templates as ET

    p = ROOT / "tests" / "data" / "event_frame_generic" / "note_detail_page_1458.jpg"
    img = cv2.imdecode(_np.fromfile(str(p), dtype=_np.uint8), cv2.IMREAD_COLOR)
    assert img is not None
    assert ET.find_event_boxes(img, kind="event_panel") == []
    # in_run 时详情页那张画**也会**被检出（YOLO 不管 UI/场景）—— 记录这个的事实，靠 kind 闸门挡
    assert len(ET.find_event_boxes(img, kind="in_run")) >= 1
