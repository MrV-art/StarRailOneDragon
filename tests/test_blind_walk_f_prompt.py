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
    """闭眼门+无事件 分支必须先查 F 提示（复用白名单），再盲走。"""
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    block = text[i:i + 3200]
    i_lab = block.index("_prompt_label()")
    i_press = block.index("_should_press_f(")
    i_walk = block.index('_send_key_raw("w", up=False)')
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
    block = text[i:i + 5200]
    assert "_exit_door_strict(allow_search=True)" in block, "盲走预算用完必须真的调 I7 过门链"


def test_walk_is_short_step():
    """盲走必须是小步（≤1 秒按下），不能长按冲过头。"""
    text = _src()
    i = text.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    block = text[i:i + 3200]
    # 只检查"按下 W 之后"的那次 sleep（前面还有读标签/侧移的 sleep）
    j = block.index('_send_key_raw("w", up=False)')
    m = re.search(r'time\.sleep\(([0-9.]+)\)', block[j:])
    assert m and float(m.group(1)) <= 1.0, "盲走步长必须 ≤1.0 秒"
