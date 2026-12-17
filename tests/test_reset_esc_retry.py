# -*- coding: utf-8 -*-
"""重置循环：in_run 下 ESC 被吞（kind 不变）要重发；3 次都没反应要提前失败。

2026-12-17 14:09 实机：重置循环里 ESC 只发了一次（esc=1），之后 95s 一直 in_run 空转
（`_inrun_esc_pending` 要等 kind 变才解锁，kind 不变就再也按不了）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_reset_retries_esc_when_kind_stuck_in_run(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    presses = []
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run")
    monkeypatch.setattr(R, "_send_key_raw", lambda *a, **k: presses.append(k.get("up")) or True)
    ok, detail = R._reset_position_closed(timeout=20.0)
    assert ok is False
    assert detail == "ESC_NO_EFFECT"
    # 3 次 ESC × (down + up) = 6 次调用
    assert presses.count(False) == 3, presses
    assert presses.count(True) == 3, presses
