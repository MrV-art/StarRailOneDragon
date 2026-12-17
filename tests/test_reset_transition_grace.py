# -*- coding: utf-8 -*-
"""重置循环：点完「暂离」后的过渡期里，in_run 分支不许再按 ESC。

2026-12-17 14:24 run18 实机：点「暂离」后 0.87s 读到的还是 in_run（过渡未开始），
0.5s 后又按了 ESC（第 3/3 次）⇒ 打断过渡 ⇒ 一直 in_run ⇒ 误判「ESC 无响应」⇒ 提前退出。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_no_esc_during_transition_after_leave(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    events = []  # (name, 时刻)
    kinds = ["in_run", "in_run", "pause", "in_run", "world_entrance"]
    pos = [0]

    def _kind(*a, **k):
        i = min(pos[0], len(kinds) - 1)
        pos[0] += 1
        return kinds[i]

    monkeypatch.setattr(R, "RESET_ACTION_GAP", 0.0)   # 让 pause 一出现就允许点（否则 0.8s 间隔会跳过）
    monkeypatch.setattr(R, "_screen_kind", _kind)
    monkeypatch.setattr(R, "_send_key_raw",
                        lambda key, *a, **k: events.append((key, time.monotonic())) or True)
    monkeypatch.setattr(R, "_click_reset_button",
                        lambda *a, **k: events.append(("click_leave", time.monotonic())) or True)

    ok, _detail = R._reset_position_closed(timeout=7.0)
    assert ok is False
    names = [n for n, _t in events]
    assert "click_leave" in names, events
    t_leave = events[names.index("click_leave")][1]
    esc_after = [t for (n, t) in events if n == "esc" and t > t_leave]
    assert not esc_after, f"暂离后的过渡期内又按了 ESC：{esc_after}"
    assert "f" in names, "过渡后到 world_entrance 应按 F（没按说明保护期把流程也挡住了）"
