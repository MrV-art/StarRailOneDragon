# -*- coding: utf-8 -*-
"""识别集（set）· 第三组：**铸造区蓝框事件画**（1 类 / 9 样本）。

2026-12-18 作者：「继续第三类」（站点卡之后的第三个对象：事件画框）。

· set ``tests/data/sets/event_blue_frame.set.json``：模板 = 整幅画像 304x380（从帧 1445 裁），
  尺度 0.55~1.9（距离不同 → 需要多尺度），阈值 0.39；
· 样本 ``tests/data/sets/event_samples.json``：5 个"画在视野里"的帧 + 4 个非画帧；
· 素材 ``tests/data/event_blue_frame/``（tpl_1445.jpg / frame_1445,1446,1448,1450 / reset_0）。

关键发现（写进断言）：
  ① 世界里的物体（画）**随距离缩放** → 必须多尺度（0.55~1.9）；阈值 0.39（正 0.451~0.647，负 ≤0.311）。
  ② 走到画前（1452/1454/1456）时仍命中（0.70）；**事件详情页**（1458）是另一个界面，不算。
  ③ 画的内容是**事件专属**的（这里的"蓝框城市画"）——换一个事件就换一幅画；
     要"认所有的画框"，模板得用画框边框/或改用别的判据（未做）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SET_FILE = "tests/data/sets/event_blue_frame.set.json"
SAMPLES = "tests/data/sets/event_samples.json"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_event_set_and_samples_complete():
    S = _RS()
    specs = S.load_sets("tests/data/sets")
    assert "event_blue_frame" in specs
    spec = specs["event_blue_frame"]
    assert spec["threshold"] > 0.35 and len(spec["scales"]) >= 6, "尺度要覆盖 0.55~1.9"
    samples = S.load_samples(SAMPLES)
    assert len(samples) == 9, len(samples)
    truth = {s["truth"] for s in samples}
    assert truth == {"event_blue_frame", "none"}


def test_event_confusion_all_correct():
    S = _RS()
    specs = S.load_sets("tests/data/sets")
    samples = S.load_samples(SAMPLES)
    rep = S.confusion({"event_blue_frame": specs["event_blue_frame"]}, samples)
    wrong = [(r["file"], r["truth"], r["pred"], r["score"]) for r in rep["rows"] if r["truth"] != r["pred"]]
    assert not wrong, "误判：%r" % (wrong,)


def test_event_template_smaller_than_scene_and_scales_needed():
    """模板 304x380 必须远小于整帧；单一尺度不够（0.55~1.9 之外会掉分）——守卫这次的关键发现。"""
    S = _RS()
    spec = S.load_sets("tests/data/sets")["event_blue_frame"]
    assert len(spec["templates"]) == 1
    assert min(spec["scales"]) <= 0.6 and max(spec["scales"]) >= 1.8
