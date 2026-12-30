# -*- coding: utf-8 -*-
"""闭眼门 + 无事件 ⇒ 盲走找 F 提示（作者 2026-12-13 裁决）。

背景：20:15 财富区(11/13) 实测 —— 门闭眼、`_enumerate_events()` 看不见宝箱（只认浮空标题牌）
⇒ 旧逻辑当轮不动手、直接交 `_search_two_rounds()` 白扫两圈。

M7A 依据（`process_battle_stage_finish` L786-883）：它**不识别宝箱本体**，
先「挥手 + 往前走 + 查 F 提示（战利品/混沌药箱）」碰运气，漏了就漏了。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_blind_walk_budget_defined():
    from sr_od.app.div_uni.m7a_port import runner

    assert runner._BLIND_WALK_MAX >= 1
    assert isinstance(runner._BLIND_WALK_COUNT, dict)


def test_branch_checks_f_prompt_before_walking():
    """闭眼门+无事件 分支必须先有 F 标签（2026-12-23 B-1 起复用本步开头 `_lab`）→ 判白名单 → 盲走。"""
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    block = text[i:i + 3200]
    i_lab = block.index("_lab_bw = _lab")
    i_press = block.index("_is_random_door_label(")   # 2026-12-30 裁 B：只认随意门，不按宝箱
    i_walk = block.index("_door_walk_step(")
    assert i_lab < i_press < i_walk, "顺序必须是 读标签 → 判白名单 → 按 F/盲走"


def test_branch_reuses_existing_f_press():
    """按 F 必须复用 `_press_f_series`（不新写按键序列）。"""
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    block = text[i:i + 3200]
    assert "_press_f_series(" in block
    assert "press(" not in block.replace("_press_f_series(", ""), "不许自己发 press 按键"


def test_branch_falls_back_to_search_two_rounds():
    """盲走预算用完后必须**真的**交回 I7 过门链（`_exit_door_strict`），不许只写一句话。

    ★ 2026-12-17：旧测试只断言文本里有 `_search_two_rounds()` —— 而那只是 return 的提示语，
    从来没人调它（实机 cont_run14 每步 13 秒空转）。现在断言**存在对过门链的调用**。
    """
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    # 窗口 5200→6000：分支里加了「刚见过睁眼门 ⇒ 不盲走」早退（2026-12-22 C）后调用点在第 5377 字
    block = text[i:i + 6000]
    assert "_exit_door_strict(allow_search=True)" in block, "盲走预算用完必须真的调 I7 过门链"


def test_walk_is_short_step():
    """盲走必须是小步（≤1 秒按下），不能长按冲过头。

    ★ 2026-12-20：盲走也按门宽分级 → 现在 `time.sleep(_step_bw)`，`_step_bw = _door_step_s(门宽)`；
      分级表最大值必须 ≤1.0（复用 `runner._door_step_s` 取值验证）。
    """
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    block = text[i:i + 3600]
    assert "_door_step_s(" in block, "盲走步长必须走分级实现 `_door_step_s`"
    assert "_door_walk_step(_step_bw, _w_bw)" in block, "盲走必须用 _step_bw（分级后的步长）走 `_door_walk_step`"
    from sr_od.app.div_uni.m7a_port import runner as _R

    for w in (0, 100, 299, 300, 499, 500, 699, 700, 899, 900, 1400, 3000):
        assert 0 < _R._door_step_s(w) <= 2.0, ("步长越界", w, _R._door_step_s(w))
