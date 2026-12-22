# -*- coding: utf-8 -*-
"""结算报告页（settle_report）—— 过门链/面板链/战斗区/重置 都不认它 → run52 卡 12 分钟。

2026-12-22 作者：「是不是可以在状态机里加上这个画面」→ 状态机里**本来就有**（ui_flow.STATE_TABLE、
_flow_step_once_raw 的 settle_report 分支、fsm.WORLD_SETTLING），缺的是 `_our_battle_stage` →
`_battle_step` → `_exit_door_strict` → `_center_and_pass` → `_handle_panels_until_stage` 这条链
**不去查 `_screen_kind()`**（面板链只看 4 个关键词、重置没有 settle_report 分支空等 90s）。
修：这些子链看到 settle_report ⇒ 立刻停手把控制交回主循环（check_click_return 收尾）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


def _src():
    return SRC.read_text(encoding="utf-8")


def test_state_table_already_has_settle_report():
    """状态机里本来就有这个画面（作者问「能不能加」——答案是早就加了）。"""
    uf = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py").read_text(encoding="utf-8")
    assert "settle_report" in uf and "分析报告" in uf
    fsm = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "fsm.py").read_text(encoding="utf-8")
    assert "WORLD_SETTLING" in fsm


def test_subchains_consult_screen_kind():
    s = _src()
    i = s.index("def _handle_panels_until_stage")
    seg = s[i:i + 2600]
    assert "_screen_kind()" in seg and "settle_report" in seg, "面板链要先查状态机"
    i = s.index("def _center_and_pass")
    seg = s[i:i + 2200]
    assert "SETTLE_REPORT" in seg and "settle_report" in seg
    i = s.index("def _exit_door_strict")
    j = s.index("\ndef ", i + 10)
    seg = s[i:j]
    assert "SETTLE_REPORT" in seg
    i = s.index("def _our_battle_stage")
    seg = s[i:i + 1400]
    assert "settle_report" in seg and "_screen_kind()" in seg, "战斗区入口必须先看状态机"
    i = s.index("def _battle_step")
    seg = s[i:i + 1500]
    assert "settle_report" in seg and "_screen_kind()" in seg
    assert 'elif kind == "settle_report":' in s, "重置要认 settle_report（原来落 else 空等 90s）"


def test_panel_chain_stops_on_settle_report(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "")
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "settle_report")
    clicked = []
    monkeypatch.setattr(R, "_send_click_norm", lambda *a, **k: clicked.append(a))
    assert R._handle_panels_until_stage(max_rounds=3) is False
    assert clicked == [], "看到结算页不许再点空白"


def test_battle_step_stops_on_settle_report(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "settle_report")
    out = R._battle_step(max_walk=0.1)
    assert "settle_report" in out


def test_reset_bails_out_fast_on_settle_report(monkeypatch):
    import time as _t
    R = _R()
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "settle_report")
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None)
    t0 = _t.monotonic()
    ok, detail = R._reset_position_closed(timeout=8.0)
    assert ok is False and "SETTLE_REPORT" in detail, detail
    assert _t.monotonic() - t0 < 3.0, "应当立刻交回，不许空等 90s"

def test_our_battle_stage_consumes_settle_report_terminal():
    """run53：`_exit_door_strict` 返回 SETTLE_REPORT，但 `_our_battle_stage` 只认 EXIT_PASSED
    ⇒ 结算页被当「找不到门」继续走 battle 环 / M7A 路线 / 环视，原地空转 24 分钟。

    守卫（同类入口全局扫）：`_our_battle_stage` 里**每一处** `_exit_door_strict(` 调用行
    之后 700 字符内必须同时消费 EXIT_PASSED 与 SETTLE_REPORT（终态字符串扩了，调用方必须同步）。"""
    import re
    s = _src()
    i = s.index("def _our_battle_stage")
    j = s.index("\ndef ", i + 10)
    seg = s[i:j]
    calls = [m.start() for m in re.finditer(r"^[^\n#]*_exit_door_strict\(", seg, re.M)]
    assert len(calls) == 2, "期望 2 处调用，实际 %d" % len(calls)
    for pos in calls:
        tail = seg[pos:pos + 700]
        assert "EXIT_PASSED" in tail and "SETTLE_REPORT" in tail, "调用点没消费 SETTLE_REPORT 终态"


def test_our_battle_stage_returns_on_settle_terminal(monkeypatch):
    """行为守卫：过门链返回 SETTLE_REPORT ⇒ 立刻返回，不许再进 `_advance_stage_loop`（battle 环 150s）。"""
    R = _R()
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run")
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "(13/13)第三位面-首领")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "?", "首领"))
    monkeypatch.setattr(R, "_orientation_reload", lambda *a, **k: False)
    monkeypatch.setattr(R, "_is_area_cleared", lambda *a, **k: True)
    monkeypatch.setattr(R, "_exit_door_strict", lambda *a, **k: "SETTLE_REPORT")
    called = []
    monkeypatch.setattr(R, "_advance_stage_loop", lambda *a, **k: called.append("advance") or False)
    R._our_battle_stage(object())
    assert called == [], "过门链终态=SETTLE_REPORT 后仍在走 battle 环"


def test_exit_door_strict_bails_at_entry_on_settle_report(monkeypatch):
    """入口已是结算页 ⇒ 不许转视角/判门，立刻返回 SETTLE_REPORT。"""
    R = _R()
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "settle_report")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None)
    def _boom(*a, **k):
        raise AssertionError("入口守卫失效：结算页上不许再转视角")
    monkeypatch.setattr(R, "_turn_step", _boom)
    assert R._exit_door_strict() == "SETTLE_REPORT"
