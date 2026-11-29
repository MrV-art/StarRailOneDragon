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

    # ③ 转视角**两级**（作者 2026-11-29 要求区分）：
    #    打完怪找门 / 事件区找下一个 ⇒ 搜索级也允许
    for reason in ("after_battle_find_door", "event_area_find_next"):
        assert MP.turn_allowed(reason, MP.TURN_FINE)
        assert MP.turn_allowed(reason, MP.TURN_SEARCH), f"{reason} 应允许搜索级转视角"
    #    门已在视野内 ⇒ **只允许微调**，不允许搜索
    assert MP.turn_allowed("door_in_view_center", MP.TURN_FINE)
    assert not MP.turn_allowed("door_in_view_center", MP.TURN_SEARCH), \
        "门已可见时不许转大圈搜索"
    #    战斗区找怪 / 无目标区 ⇒ 两级都禁止
    for reason in ("battle_search_enemy", "no_target_area"):
        assert not MP.turn_allowed(reason, MP.TURN_FINE)
        assert not MP.turn_allowed(reason, MP.TURN_SEARCH)

    #    微调是**阻尼闭环**（作者 2026-11-29：不限次数，像阻尼振荡逼近中心）
    fine = MP.turn_params(MP.TURN_FINE)
    assert fine["dx_ratio"] < MP.turn_params(MP.TURN_SEARCH)["dx_ratio"]
    # 微调是 PI 闭环（作者 2026-11-29）：必须有 kp / ki / 积分限幅 / 收敛容差
    assert fine["kp"] > 0, "PI 控制需要比例系数"
    assert fine["ki"] > 0, "PI 控制需要积分系数"
    assert fine["i_clamp_px"] > 0, "必须有积分限幅（防 windup）"
    assert fine["tol_px"] > 0 and fine["max_iter"] >= 8

    # ④ fail-closed：未登记的理由一律不允许
    assert not MP.move_allowed("something_not_registered")


def test_unstick_limited_to_three() -> None:
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    assert MP.MOVE_POLICY["unstick"]["max_times"] == 3  # 作者：脱困 3 次
    assert MP.MOVE_POLICY["approach_enemy"]["step_seconds"] <= 0.5  # 小幅向前


def test_door_tracker_occlusion_means_centered() -> None:
    """作者口径：角色挡住门 = 门在中心。跟踪器应把这种情况判成"已居中"。"""
    from sr_od.app.div_uni.m7a_port.door_tracker import DoorTracker

    tr = DoorTracker(center_px=960.0)
    # 逼近中心的过程（实测序列）
    for meas, dx in ((120.5, -0.313), (1203.5, 0.034), (1089.5, 0.022), (1024.5, 0.020)):
        tr.predict(dx)
        tr.update(meas, dx)
    assert abs(tr.error()) < 120, f"跟踪器误差过大: {tr.error()}"
    # 之后被角色遮挡，连续丢失
    tr.miss()
    assert tr.likely_centered(60), f"遮挡时应判为已居中（误差 {tr.error()}）"


def test_door_tracker_not_centered_when_far() -> None:
    from sr_od.app.div_uni.m7a_port.door_tracker import DoorTracker

    tr = DoorTracker(center_px=960.0)
    tr.predict(0.0)
    tr.update(200.0, 0.0)          # 门在很左边
    tr.miss()
    assert not tr.likely_centered(60), "门还在边上时不能判已居中"
