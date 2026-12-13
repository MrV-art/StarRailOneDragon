# -*- coding: utf-8 -*-
"""「是否在局内」只由状态机回答（闸门 ㉕ 的回归）。

事故（2026-12-13 15:0x，P0 影子跑 `verify1.log`）：
    大世界/手机菜单里仍执行「清区域 → 重置位置 → 按 ESC 找暂离」，
    连按 4 次 ESC 报「试了 3 次仍打不开暂停面板」——
    因为 `clear_area()` 是 `run()` 的**兜底分支**（15 个 if 都没认领就掉进去）。

作者裁决：「交给状态机来判断」+「甲」：
    in_run / choice / station / popup_close / pause 这 5 个界面**只可能在局内**，
    见到任一都算「在局内」；world / menu / guide / du_* 一律不算。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _ui():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def _du():
    import div_uni_auto

    return div_uni_auto


def test_in_area_states_is_the_five_agreed():
    """作者裁决「甲」：5 个局内界面。改这张表要作者同意。"""
    assert _ui().IN_AREA_STATES == ("in_run", "choice", "station", "popup_close", "pause")


@pytest.mark.parametrize("state", ["in_run", "choice", "station", "popup_close", "pause"])
def test_new_states_are_in_area(state):
    assert _ui().is_in_area_state(state) is True


@pytest.mark.parametrize("state", ["world", "menu", "guide", "fenxiang", "du_tab",
                                   "du_home", "du_mode_select", "du_confirm"])
def test_outside_states_are_not_in_area(state):
    """局外界面一律不算局内 —— 这是今天事故的直接防线。"""
    assert _ui().is_in_area_state(state) is False


@pytest.mark.parametrize("legacy,expect", [
    ("in_area", True), ("pause_panel", True), ("pick_station", True),
    ("bless_choose", True), ("popup_blank", True),
    ("phone_menu", False), ("settle", False), ("mode_select", False),
])
def test_legacy_names_are_mapped(legacy, expect):
    """旧路径 status 名必须经对照表归一（两套状态机并存期的唯一桥梁）。"""
    assert _ui().is_in_area_state(legacy) is expect


def test_unknown_or_none_is_not_in_area():
    """读不出界面 ⇒ 不算局内（不知道就别动区域）。"""
    assert _ui().is_in_area_state(None) is False
    assert _ui().is_in_area_state("") is False
    assert _ui().is_in_area_state("完全不认识的状态") is False


def test_alias_values_all_exist_in_tables():
    """对照表的目标名必须是真实状态名（防写错字符串——ruff 抓不到这类错）。"""
    ui = _ui()
    # 从两张表里收集真实状态名
    known = set()
    for tbl in (ui.STEPS, ui.EXIT):
        known |= {row[0] for row in tbl}
    for legacy, target in ui.LEGACY_STATE_ALIAS.items():
        assert target in known, f"{legacy} → {target} 不是 STEPS/EXIT 里的状态名"


def test_legacy_helper_uses_state_machine():
    """旧路径必须通过 `_in_area_now()` 问状态机，不许自己判。"""
    DU = _du()
    assert DU._in_area_now("in_area") is True
    assert DU._in_area_now("phone_menu") is False


def test_switch_can_restore_old_behaviour():
    """开关 `USE_STATE_MACHINE_GUARD=0` 时退回旧行为（永远清区域）。"""
    DU = _du()
    old = DU.USE_STATE_MACHINE_GUARD
    try:
        DU.USE_STATE_MACHINE_GUARD = False
        assert DU._in_area_now("phone_menu") is True
    finally:
        DU.USE_STATE_MACHINE_GUARD = old


def test_gate_25_passes():
    """闸门 ㉕ 本体必须通过（clear_area 有守卫 / 动作函数不自己判界面 / 状态名真实）。"""
    gate = _ROOT / "tools" / "dbg" / "state_machine_gate.py"
    r = subprocess.run([sys.executable, str(gate)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
