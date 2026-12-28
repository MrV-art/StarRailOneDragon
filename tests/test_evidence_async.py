# -*- coding: utf-8 -*-
r"""存证写盘放后台线程（2026-12-28 作者：「截图可以先放内存，后台线程存盘嘛」）。

`evidence.record()` 只算 rec + 把帧放队列**立刻返回**（不堵主循环）；worker 线程做
cv2.imencode(4K q85) + 写 jpg + 追加 index.jsonl + prune。要等落盘用 `evidence.flush()`。
队列有界（`_Q_MAX`）：满了这一帧只记 jsonl（`frame=""`）不存图 —— 绝不堵主循环。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _setup(monkeypatch, tmp_path):
    from sr_od.app.div_uni.m7a_port import evidence

    monkeypatch.setattr(evidence, "FRAMES", tmp_path / "frames")
    monkeypatch.setattr(evidence, "KEEP", tmp_path / "frames" / "_keep")
    return evidence


def test_record_returns_immediately_and_flush_writes(tmp_path, monkeypatch):
    ev = _setup(monkeypatch, tmp_path)
    img = np.zeros((60, 80, 3), dtype=np.uint8)
    rec = ev.record(img, kind="flow", action="", result="")
    assert rec["frame"], "record 立刻返回 rec（文件名已有；写盘在后台）"
    assert ev.flush(10.0) is True
    day = tmp_path / "frames" / rec["day"]
    assert (day / rec["frame"]).is_file(), "flush 之后 jpg 应已写盘"
    lines = (day / "index.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(x).get("seq") == rec["seq"] for x in lines)


def test_seq_unique_for_burst(tmp_path, monkeypatch):
    ev = _setup(monkeypatch, tmp_path)
    img = np.zeros((30, 40, 3), dtype=np.uint8)
    recs = [ev.record(img, kind="action", action="input") for _ in range(5)]
    seqs = [r["seq"] for r in recs]
    assert len(set(seqs)) == 5, seqs
    assert len({r["frame"] for r in recs}) == 5
    assert ev.flush(10.0)
    day = tmp_path / "frames" / recs[0]["day"]
    lines = (day / "index.jsonl").read_text(encoding="utf-8").splitlines()
    got = {json.loads(x).get("seq") for x in lines}
    assert set(seqs) <= got


def test_annotate_goes_through_same_writer(tmp_path, monkeypatch):
    ev = _setup(monkeypatch, tmp_path)
    img = np.zeros((30, 40, 3), dtype=np.uint8)
    rec = ev.record(img, kind="flow")
    ev.annotate(rec, result="结论X")
    ev.flush(10.0)
    day = tmp_path / "frames" / rec["day"]
    lines = [json.loads(x) for x in (day / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(x.get("patch") and x.get("result") == "结论X" and x.get("seq") == rec["seq"] for x in lines)


def test_queue_full_falls_back_to_jsonl_only(tmp_path, monkeypatch):
    """后台跟不上（队列满）⇒ 这一帧只记 jsonl、不存图（frame=""），不堵主循环。"""
    ev = _setup(monkeypatch, tmp_path)
    monkeypatch.setattr(ev, "_Q_MAX", 0)
    img = np.zeros((30, 40, 3), dtype=np.uint8)
    rec = ev.record(img, kind="action", action="input")
    assert rec["frame"] == "", "队列满时该帧只记 jsonl、不存图"
    assert ev.flush(10.0)
    day = tmp_path / "frames" / rec["day"]
    assert list(day.glob("*.jpg")) == []
    lines = (day / "index.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(x).get("seq") == rec["seq"] for x in lines)
