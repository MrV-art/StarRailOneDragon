# -*- coding: utf-8 -*-
"""画面相似度**监控**（frame_watch）：只观测、不改决策。

2026-12-18 作者：「不急着迁移……先作为一种监控手段，用来给你监控是否有卡点」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _W():
    from sr_od.app.div_uni.m7a_port import frame_watch

    return frame_watch


def _img(v=60, seed=0):
    rng = np.random.default_rng(seed)
    return (rng.integers(0, 200, (360, 640, 3), dtype=np.uint8) + v).astype(np.uint8)


def test_streak_counts_same_and_warns(monkeypatch, tmp_path):
    W = _W()
    monkeypatch.setattr(W, "_WATCH_FILE", tmp_path / "sim_watch.jsonl")
    W.reset_state()
    logs = []
    monkeypatch.setattr(W.log, "warning", lambda *a, **k: logs.append(a[0] % a[1:] if len(a) > 1 else a[0]))
    base = _img(60)
    r = W.observe(base, flow_seq=1)
    assert r["same"] is False and r["streak"] == 0
    for i in range(2, 8):
        r = W.observe(base, flow_seq=i)
        assert r["same"] is True
        assert r["streak"] == i - 1
    # 连续 5 步同屏 ⇒ 到 5 时打一条 [监控] warning
    assert any("[监控]" in str(x) and "5" in str(x) for x in logs), logs
    lines = (tmp_path / "sim_watch.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 7


def test_different_frame_resets_streak(monkeypatch, tmp_path):
    W = _W()
    monkeypatch.setattr(W, "_WATCH_FILE", tmp_path / "sim_watch.jsonl")
    W.reset_state()
    a, b = _img(60, 1), _img(160, 2)
    W.observe(a, 1)
    W.observe(a, 2)
    r = W.observe(b, 3)
    assert r["same"] is False and r["streak"] == 0


def test_flow_step_once_observes_frame():
    """2026-12-21：frame_watch.observe 必须真的被 flow_step_once 调（之前只有单测没接线）。"""
    code = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    i = code.index("def flow_step_once(")
    block = code[i:code.index("def _our_loop(", i)] if "def _our_loop(" in code[i:] else code[i:i + 4000]
    assert "frame_watch" in block and "observe(" in block, "flow_step_once 没调 frame_watch.observe"


def test_watch_screen_is_same_uses_frame_sim_thresholds():
    """独立监控脚本的「同屏」判据必须复用 frame_sim 阈值（不另写一套）。"""
    import importlib.util

    p = ROOT / "tools" / "dbg" / "watch_screen.py"
    assert p.is_file(), "缺 tools/dbg/watch_screen.py"
    spec = importlib.util.spec_from_file_location("_ws_probe", str(p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.is_same({"mean_abs": 10.0, "ncc": 0.90}) is True
    assert m.is_same({"mean_abs": 10.1, "ncc": 0.90}) is False
    assert m.is_same({"mean_abs": 5.0, "ncc": 0.89}) is False
    assert m.is_same({"mean_abs": 0.0, "ncc": 0.99}) is True
