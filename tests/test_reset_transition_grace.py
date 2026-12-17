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

    monkeypatch.setattr(R, "RESET_ACTION_GAP", 0.0)
    monkeypatch.setattr(R, "_wait_pause_panel_ready", lambda *a, **k: True)   # 仿真没有面板淡入   # 让 pause 一出现就允许点（否则 0.8s 间隔会跳过）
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


def test_leave_retry_when_still_in_run(monkeypatch):
    """run20 实机 16:17：点完「暂离」面板关了却还在 in_run ⇒ 重开暂停面板再点一次「暂离」，
    不把它算成「ESC 没反应」提前退出。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    st = {"kind": "in_run", "leave_clicks": 0}
    monkeypatch.setattr(R, "RESET_ACTION_GAP", 0.0)
    monkeypatch.setattr(R, "_wait_pause_panel_ready", lambda *a, **k: True)   # 仿真没有面板淡入
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: st["kind"])

    def _press(key, *a, **k):
        if key == "esc":
            if st["kind"] == "in_run":
                st["kind"] = "pause"
        elif key == "f":
            st["kind"] = "du_home"
        return True

    def _click(name, *a, **k):
        if name == "暂离":
            st["leave_clicks"] += 1
            if st["leave_clicks"] <= 1:
                st["kind"] = "in_run"          # 第 1 次：面板关了但还在局内
            else:
                st["kind"] = "world_entrance"
            return True
        if name == "继续进度":
            st["kind"] = "in_run"
            return True
        return False

    monkeypatch.setattr(R, "_send_key_raw", _press)
    monkeypatch.setattr(R, "_click_reset_button", _click)
    ok, detail = R._reset_position_closed(timeout=25.0)
    assert ok is True, detail
    assert st["leave_clicks"] == 2, "第 1 次暂离没生效 ⇒ 必须重开暂停面板再点一次"

def test_leave_click_captures_pre_click_frame():
    """★ 2026-12-18：点「暂离」**之前**要存一帧（带点击点）——
    旧的 leave_noeffect 是点完才拍的（画面已是 in_run），看不出那一下落在哪个像素。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    i = src.index("def _click_reset_button(")
    body = src[i:src.index("def _reset_position_closed(", i)]
    assert "leave_target_" in body, "点「暂离」前没有存帧"
    assert body.index("leave_target_") < body.index("_send_click_norm(rx, ry)"), "存帧必须在点击之前"
