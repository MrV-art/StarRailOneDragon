# -*- coding: utf-8 -*-
"""watch_screen.py 的两处调参（2026-12-21 作者「改吧」）：
① 默认 same-seconds 120 → 75（run43 实机卡住时最长同屏 114s，120 差 6s 不告警）；
② 只在 run_continuous 还在写日志时才告警（否则游戏静止也每 2 分钟喊一次冤）。
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WS = _ROOT / "tools" / "dbg" / "watch_screen.py"


def _mod():
    spec = importlib.util.spec_from_file_location("watch_screen_mod", str(_WS))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_default_same_seconds_is_75():
    src = _WS.read_text(encoding="utf-8")
    assert "default=75.0" in src, "默认同屏告警阈值必须是 75 秒"
    assert "--no-run-gate" in src and "--run-active-seconds" in src


def test_run_active_by_log_mtime(tmp_path, monkeypatch):
    m = _mod()
    monkeypatch.setenv("TEMP", str(tmp_path))
    assert m._run_active(60)[0] is False, "没有 cont_run*.log ⇒ 不活跃"
    f = tmp_path / "cont_run99.log"
    f.write_text("a\nb\n", encoding="utf-8")
    active, p, age = m._run_active(60)
    assert active and os.path.basename(p) == "cont_run99.log" and age < 10
    os.utime(f, (f.stat().st_mtime - 3600,) * 2)
    assert m._run_active(60)[0] is False, "日志一小时没动 ⇒ run 不在"


def test_last_line():
    m = _mod()
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as fh:
        fh.write("line1\nline2\n\n")
        p = fh.name
    try:
        assert m._last_line(p) == "line2"
    finally:
        os.unlink(p)
