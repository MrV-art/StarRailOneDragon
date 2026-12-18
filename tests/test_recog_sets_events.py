# -*- coding: utf-8 -*-
"""识别集第三组（重建）：**事件画 41 类** —— 建在 `assets/du` 现有语料上（不是自己裁）。

作者 2026-12-18：「我们的素材很多…」（发现了既有事件语料）→ 选「用现有语料重建第三组」。

- 类 = `assets/du/events/clean/index.json` 的 41 个 id；模板 = `events/clean/<id>.png`；
- 样本 = `events_all/b/c/d` 里能映射到 id 的 199 张（sha 相同 或 alias 反查）+ 8 张 none；
- 结构：`tests/data/sets/events/*.set.json`（41）+ `samples.json`。

这里只抽样子集跑 `classify`（全量 199 张要 ~100s，报告见 `debug/confusion_events.json`，
由 `tools/dbg/build_event_sets.py` 生成后手工跑一次）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

SETS = "tests/data/sets/events"
SAMPLES = SETS + "/samples.json"


def _S():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def _imread(p):
    import numpy as np
    import cv2

    buf = np.fromfile(str(p), dtype=np.uint8)
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if buf.size else None


def test_event_sets_and_samples_complete():
    S = _S()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SAMPLES)
    assert len(specs) == 41, sorted(specs)
    pos = [s for s in samples if s["truth"] != "none"]
    neg = [s for s in samples if s["truth"] == "none"]
    assert len(pos) == 199, len(pos)
    assert len(neg) >= 8, len(neg)
    for n, sp in specs.items():
        assert sp["templates"], n
        assert sp["scales"] == [1.0], n
        assert abs(sp["threshold"] - 0.96) < 1e-9, n
        for tp in sp["templates"]:
            assert (ROOT / tp).is_file(), tp
        assert sp["positives"], n


def test_chinese_path_templates_readable():
    """事件语料全是中文名 —— `cv2.imread` 打不开中文路径（本次踩到），必须走 imdecode。"""
    S = _S()
    specs = S.load_sets(SETS)
    frame = _imread(ROOT / "assets/du/events_all/events_c__伶人戏法.png")
    assert frame is not None
    res = S.classify(frame, specs)
    assert res["label"] != "none", res
    assert res["score"] >= 0.96, res


def test_event_classify_subset_all_correct():
    """抽 12 张正样本 + 2 张负样本：全对，且正样本分数 ≥0.96。"""
    S = _S()
    specs = S.load_sets(SETS)
    samples = S.load_samples(SAMPLES)
    pos = [s for s in samples if s["truth"] != "none"]
    neg = [s for s in samples if s["truth"] == "none"]
    pick = pos[::17][:12] + neg[:2]
    for s in pick:
        img = _imread(ROOT / s["file"])
        if img is None:
            pytest.skip("素材缺失：%s" % s["file"])
        res = S.classify(img, specs)
        assert res["label"] == s["truth"], (s["file"], s["truth"], res["label"], res["score"])
        if s["truth"] != "none":
            assert res["score"] >= 0.96, (s["file"], res["score"])


def test_event_sets_built_from_corpus_not_handcut():
    """守卫：模板必须是 `assets/du/events/clean/<id>.png`（不许又自己去实机帧里裁一套）。"""
    S = _S()
    specs = S.load_sets(SETS)
    for n, sp in specs.items():
        assert sp["templates"] == ["assets/du/events/clean/%s.png" % n], (n, sp["templates"])
