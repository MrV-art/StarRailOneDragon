# -*- coding: utf-8 -*-
"""主循环「预期下一个节点」oracle（2026-12-20，作者：覆盖扩到主循环所有分支）。

- 每个界面分支动作发出后 `runner._note_action(kind)` 记下允许集（`ui_flow.MAIN_NEXT_ALLOW[kind]`）；
- 下一步开头读到界面 `runner._oracle_step_check(kind)`：`unknown` 算过渡（不清）；到了别的界面 ⇒ warning。
- **只记不改流程**（先跑一轮实机看会不会误报）。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

BRANCH_KINDS = {
    "enemy_info", "adventure_exit", "settle_report", "pause", "reward_panel", "du_confirm",
    "du_home", "du_mode_select", "reward_popup", "event_story", "event_options", "station_select", "choice_page",
    "mask", "login", "kicked", "world_entrance", "main", "guide", "phone_menu",
    "supply_popup", "item_desc", "choice_detail",
    # ★ 2026-12-31：人才管理阶段·招聘阶段（runner._flow_step_once_raw 的 talent_recruit 分支）
    "talent_recruit",
}
# ★ 2026-12-31：表驱动（ui_flow EXIT）的状态名也会进 `_note_action`（如 popup_close），一并算词表
STATES = BRANCH_KINDS | {"in_run", "unknown", "popup_close"}


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _UF():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def test_main_next_allow_covers_all_branch_kinds():
    A = _UF().MAIN_NEXT_ALLOW
    missing = BRANCH_KINDS - set(A)
    assert not missing, missing
    for k, v in A.items():
        assert isinstance(v, tuple) and v, (k, v)
        assert all(isinstance(x, str) and x in STATES for x in v), (k, v)


def test_expected_next_passes_and_clears():
    R = _R()
    R._LAST_ACTION_EXPECT.clear()
    R._note_action("du_home")
    assert R._LAST_ACTION_EXPECT
    R._oracle_step_check("du_confirm")
    assert R._LAST_ACTION_EXPECT == []


def test_unknown_is_transition_does_not_clear():
    R = _R()
    R._LAST_ACTION_EXPECT.clear()
    R._note_action("pause")
    R._oracle_step_check("unknown")
    assert len(R._LAST_ACTION_EXPECT) == 1
    R._oracle_step_check("du_home")      # pause 允许集里有 du_home（链的落点）
    assert R._LAST_ACTION_EXPECT == []


def test_unexpected_next_warns(caplog):
    R = _R()
    R._LAST_ACTION_EXPECT.clear()
    R._note_action("du_home")
    with caplog.at_level(logging.WARNING):
        R._oracle_step_check("kicked")
    assert any("没到预期节点" in m for m in caplog.messages), caplog.messages
    assert R._LAST_ACTION_EXPECT == []


def test_note_action_ignores_unknown_key():
    R = _R()
    R._LAST_ACTION_EXPECT.clear()
    R._note_action("in_run")          # 不在 MAIN_NEXT_ALLOW
    assert R._LAST_ACTION_EXPECT == []


def test_flow_step_calls_oracle_and_branch_notes_exist():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    assert "kind = _screen_kind(frame)" in src
    assert "_oracle_step_check(kind)" in src, "主循环开头必须调跨步 oracle"
    n = src.count('_note_action("') + src.count("_note_action(kind)")
    assert n >= 16, f"_note_action 调用点太少：{n}"

def test_main_allows_in_run_after_entry_chain():
    """2026-12-21（run40 实机误报）：main 分支的动作是入口链，走完直接落 in_run。"""
    A = _UF().MAIN_NEXT_ALLOW
    assert "in_run" in A["main"], A["main"]


def test_main_allows_in_run_after_continue_progress():
    """2026-12-21（run47 实机误报 ×2）：du_mode_select 点「继续进度」直接进 in_run。"""
    A = _UF().MAIN_NEXT_ALLOW
    assert "in_run" in A["du_mode_select"], A["du_mode_select"]


def test_choice_page_allows_staying_on_choice_page():
    """2026-12-21（run48 实机误报 ×7）：多张卡的选择流程点第一张后仍在 choice_page。"""
    A = _UF().MAIN_NEXT_ALLOW
    assert "choice_page" in A["choice_page"], A["choice_page"]
