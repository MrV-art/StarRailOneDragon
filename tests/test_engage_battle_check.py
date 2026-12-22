# -*- coding: utf-8 -*-
"""源码守卫：开怪平A 循环必须**实时**看「是不是已经在打了」（run52 07:12 实录）。

事故（run52 07:11:44→07:12:46，flow#5）：
  战斗里阶段行读成残串 `'1/3'` / `'2/3'` ⇒ `_stage_key()` 是 None ⇒ `_entered_battle` 只能靠
  `_in_battle_now()`；而自动战斗下 HUD 裁区里不一定读得到「我方行动中 / 战技点」⇒ 判"未进战"
  ⇒ 旧版白点 8 次「小步+平A」（≈40 s），下一轮 flow#6 才认出「战斗中 ⇒ 本轮只观察」。

行为用例在 `tests/test_decision_smoke.py`（决策覆盖率闸门 ㉚ 只跑那个文件）：
  · `test_battle_step_checks_hud_before_click`（点前判 HUD，一次都不点）
  · `test_battle_step_hud_check_after_click_when_stage_unchanged`（点后阶段行没变也要用 HUD 复核）
这里只守**同类入口扫全局**：`_battle_engage_by_z` 的平A 循环、`_approach_and_attack` 的边走边打。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_all_attack_loops_consult_battle_hud():
    """源码守卫：所有「反复平A 开怪」的循环都必须问 `_in_battle_now()`。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")

    # ① _battle_step 的平A 循环：点前 + 点后
    i = src.index("for _tries in range(1, _ATTACK_TRIES + 1):")
    j = src.index('_log_battle_toggles("平A未进战")', i)
    seg = src[i:j]
    assert seg.count("_in_battle_now()") >= 2, "平A 循环点前/点后都要看战斗 HUD"
    assert seg.index("_in_battle_now()") < seg.index("_left_click()"), "平A 之前必须先判 HUD"

    # ② _battle_engage_by_z 的平A 循环
    e0 = src.index("def _battle_engage_by_z")
    e1 = src.index("def _left_click()", e0)
    body = src[e0:e1]
    k = body.index("for _ in range(10):")
    loop_seg = body[k:]
    assert "_in_battle_now()" in loop_seg, "_battle_engage_by_z 的平A 循环要问 HUD"
    assert loop_seg.index("_in_battle_now()") < loop_seg.index("_left_click()"), "点前先判"

    # ③ _approach_and_attack 的边走边打
    a0 = src.index("def _approach_and_attack")
    a1 = src.index("def _wait_battle_end", a0)
    assert "_in_battle_now()" in src[a0:a1], "_approach_and_attack 也要用 HUD 复核进战"
