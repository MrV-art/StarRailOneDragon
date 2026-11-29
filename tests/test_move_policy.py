# -*- coding: utf-8 -*-
"""方向键策略表回归：确保"允许/禁止"的结论与作者确认一致。

任何一条被悄悄改回 allowed=True，这个测试就红。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def test_move_policy_matches_author_rules() -> None:
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    # ① 允许的场景（作者明确需要走位）
    for reason in ("approach_door", "approach_enemy", "approach_event",
                   "approach_shop_door", "unstick", "climb_stairs"):
        assert MP.move_allowed(reason), f"{reason} 应允许走位"

    # ② 禁止的场景（作者明确反对"乱动"）
    for reason in ("cleared_roam", "patrol_search",
                   "walk_to_dead_enemy", "blind_reposition"):
        assert not MP.move_allowed(reason), f"{reason} 必须禁止走位"

    # ③ 转视角：作者三条允许 + 两条禁止
    for reason in ("turn_camera_search_door_after_battle",
                   "turn_camera_search_event",
                   "turn_camera_center_door"):
        assert MP.move_allowed(reason), f"{reason} 应允许转视角"
    for reason in ("turn_camera_search_enemy", "turn_camera_search_no_target"):
        assert not MP.move_allowed(reason), f"{reason} 必须禁止转视角"

    # ④ fail-closed：未登记的理由一律不允许
    assert not MP.move_allowed("something_not_registered")


def test_unstick_limited_to_three() -> None:
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    assert MP.MOVE_POLICY["unstick"]["max_times"] == 3  # 作者：脱困 3 次
    assert MP.MOVE_POLICY["approach_enemy"]["step_seconds"] <= 0.5  # 小幅向前
