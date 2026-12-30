# -*- coding: utf-8 -*-
"""财富区盲走策略回归（作者 2026-12-13 口述设计）。

设计：
  · 财富区盲走预算加大（12 步；普通区 6 步）
  · F 提示在白名单内          ⇒ 按 F
  · F 提示**不在**白名单      ⇒ 保持视角、向右平移 0.8s，然后交给找门
  · 一直没有 F 提示            ⇒ 走满预算后交 `_search_two_rounds()`

踩过的坑：第一版用 `_area_kind()`，ruff 报 F821（runner 里没有这个函数）
⇒ 改用唯一实现 `_stage_key()[3]` 取区域类型。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def _branch() -> str:
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    return text[i:i + 5200]


def test_wealth_budget_larger():
    from sr_od.app.div_uni.m7a_port import runner

    assert runner._BLIND_WALK_MAX_WEALTH > runner._BLIND_WALK_MAX, "财富区预算必须更大"


def test_budget_selected_by_area_kind():
    b = _branch()
    assert 'if "财富" in _kind_bw' in b, "预算没有按区域类型分支"
    assert "_BLIND_WALK_MAX_WEALTH" in b


def test_area_kind_from_single_source():
    """区域类型必须取 `_stage_key()`（唯一实现），不许自己 OCR。"""
    b = _branch()
    assert "_stage_key()" in b
    assert "_area_kind(" not in b, "runner 里没有 _area_kind（ruff F821 抓过）"


def test_non_whitelist_f_strafes_right_then_door():
    b = _branch()
    assert "_is_random_door_label(_lab_bw)" in b   # 2026-12-30 裁 B：只认随意门（不按宝箱）
    assert "_should_press_f(_lab_bw)" not in b
    assert "_strafe_checked(" in b, "非白名单 F 必须右移（不是按 F、不是直走）"
    assert '"d"' in b, "右移方向必须是 d"
    # 右移后要交回找门（下游分支在盲走预算用尽时才走，这里只要求文案里说明）
    assert "交给找门" in b


def test_whitelist_f_still_pressed():
    b = _branch()
    assert "_press_f_series(None, label_hint=_lab_bw)" in b, "白名单 F 仍必须按"

def test_post_walk_rechecks_door_without_turning():
    """作者口述：盲走过程中要**顺手查门**（不额外操作、不转视角）。"""
    b = _branch()
    assert "_door_lock_state()" in b, "盲走后没有再查门"
    assert "门已进入视野且睁眼" in b, "缺「被动发现门」的出口分支"
    # 查门不许伴随转向（只允许同一个"读标签/查门"，不许 _turn_ctx）
    j = b.index("_door_lock_state()")
    seg = b[max(0, j - 600):j]
    assert "_turn_ctx(" not in seg, "查门前不许转视角"


def test_post_walk_rechecks_f_prompt():
    b = _branch()
    assert "_lab2" in b and "立刻按 F 成功" in b, "盲走后没有再查 F 提示"
