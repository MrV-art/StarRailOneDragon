# -*- coding: utf-8 -*-
"""回归：表驱动的「动作必须有效」（2026-12-10 作者要求）。

事故：`_act` 只要发出就返回 True ⇒ 点空坐标后界面不变，执行器仍算一步「成功」，
于是 world→menu→world→menu 无限循环（日志实录 08:22 反复 `world → menu（esc）`）。

断言：
1. 动作后状态一直不变 ⇒ 连续 max_unknown 次后返回 BLOCKED_NO_EFFECT_*；
2. a↔b 来回震荡 ⇒ 返回 BLOCKED_OSCILLATION_*（不必等满 max_steps）；
3. 正常推进 ⇒ 返回 True（别把好事也拦了）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def test_no_effect_fails_fast():
    flow = _flow()
    seen = {"n": 0}

    def observe():
        return "menu"                       # 永远是 menu（点了没反应）

    def act(_action):
        seen["n"] += 1
        return True                         # 假装发出了

    ok, state = flow.run_table(flow.STEPS, done=lambda s: s == "world",
                               observe=observe, act=act, settle=0.0, max_unknown=3)
    assert ok is False
    assert state.startswith("BLOCKED_NO_EFFECT"), state
    assert seen["n"] == 3, f"应在第 3 次判定失败，实际动作 {seen['n']} 次"


def test_oscillation_detected():
    flow = _flow()
    # ★ 2026-12-16：`run_table` 加了「失败重读」（没到预期节点会再 observe 一次）——
    #   原来的固定序列 iter([...]) 假设「每步只观察一次」，被重读吃乱 ⇒ 改成**稳定世界**：
    #   观察永远返回当前状态，act 在 world↔menu 之间切换（真实游戏里两次读同一帧是同一状态）。
    world = {"s": "world"}

    def observe():
        return world["s"]

    def act(_action):
        world["s"] = "menu" if world["s"] == "world" else "world"
        return True

    ok, state = flow.run_table(flow.STEPS, done=lambda s: s == "guide",
                               observe=observe, act=act,
                               settle=0.0, max_unknown=99, max_steps=20)
    assert ok is False
    assert state.startswith("BLOCKED_OSCILLATION"), state


def test_normal_progress_still_passes():
    flow = _flow()
    seq = iter(["world", "menu", "guide", "fenxiang", "du_tab", "du_home"])
    def observe():
        try:
            return next(seq)
        except StopIteration:
            return "du_home"

    ok, state = flow.run_table(flow.STEPS, done=lambda s: s in ("du_home", "in_run"),
                               observe=observe, act=lambda a: True, settle=0.0)
    assert ok is True, state
