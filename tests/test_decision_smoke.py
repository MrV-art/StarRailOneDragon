# -*- coding: utf-8 -*-
"""决策函数**冒烟测试**（打桩执行，不需要真机）。

为什么加（2026-12-13 事故 + 覆盖率实测）：
    `_battle_step` 覆盖率 **1%**、`_flow_step_once_raw` **1%**、`_handle_event_ui` **5%**、
    `_strafe_checked` **7%**、`_prompt_label` **7%** —— 之前的测试只做"源码结构断言"
    （检查某行代码在不在），**从来没真正执行过这些函数**。
    于是 `_ENGAGE_TRIED_AREAS |= ...` 造成的 UnboundLocalError 一直没被任何测试发现，
    真机表现为"首领区不开怪、只会盲走"。

    本文件的原则：**每个分支至少执行一次**，异常必须在这里炸，而不是在真机上。

做法：monkeypatch 掉 IO/OCR/YOLO/输入，只保留决策逻辑本身。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


class _Stub:
    """记录调用的桩。"""

    def __init__(self, ret=None):
        self.calls = []
        self.ret = ret

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        return self.ret


def _patch(monkeypatch, **kw):
    R = _R()
    for name, ret in kw.items():
        monkeypatch.setattr(R, name, _Stub(ret), raising=False)


# ────────────────────────── _strafe_checked ──────────────────────────


def test_strafe_moved_true(monkeypatch):
    R = _R()
    _patch(monkeypatch, _strafe_step=None)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_frame_shift", lambda a, b: (40.0, 2.0, 0.6), raising=False)
    assert R._strafe_checked("d", 0.3) is True


def test_strafe_moved_false_but_shift_large(monkeypatch):
    """★ 2026-12-13 真机踩到：位移 169px 但 resp=0.04 ⇒ 旧判据报"没动"。

    现在：位移 ≥ STRONG 就认定移动（静置实测 0.22px，余量几十倍）。
    """
    R = _R()
    _patch(monkeypatch, _strafe_step=None)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_frame_shift", lambda a, b: (-168.9, 10.7, 0.04), raising=False)
    assert R._strafe_checked("d", 0.8) is True


def test_strafe_really_blocked(monkeypatch):
    R = _R()
    _patch(monkeypatch, _strafe_step=None)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_frame_shift", lambda a, b: (-0.2, 0.1, 0.9), raising=False)
    assert R._strafe_checked("d", 0.8) is False


def test_strafe_no_frame_returns_true(monkeypatch):
    """抓不到帧时退回开环：动作做了就算 True（不能让上层以为被挡）。"""
    R = _R()
    _patch(monkeypatch, _strafe_step=None)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: None, raising=False)
    assert R._strafe_checked("d", 0.3) is True


# ────────────────────────── _prompt_label ──────────────────────────


def test_prompt_label_prefers_ours(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_prompt_label_ours", lambda: "随意门", raising=False)
    assert R._prompt_label() == "随意门"


def test_prompt_label_fallback_increments_counter(monkeypatch, tmp_path):
    """竖带读不到 ⇒ 走单行兜底，并累加计数（作者要求可观测）。"""
    R = _R()
    monkeypatch.setattr(R, "_prompt_label_ours", lambda: "", raising=False)
    f = tmp_path / "runtime_state.json"
    monkeypatch.setattr(R, "_runtime_state_path", lambda: f, raising=False)

    class _Auto:
        @staticmethod
        def get_single_line_text(crop=None, max_retries=1):
            return "贵重战利品"

    from sr_od.app.div_uni.m7a_compat import auto as real_auto

    monkeypatch.setattr(real_auto, "get_single_line_text",
                        lambda crop=None, max_retries=1: "贵重战利品", raising=False)
    before = R._prompt_fallback_count()
    assert R._prompt_label() == "贵重战利品"
    assert R._prompt_fallback_count() == before + 1


# ────────────────────────── _battle_step ──────────────────────────


def _battle_step_env(monkeypatch, *, in_battle=False, door=None, see=False, probe=False,
                     move_ok=True, attack=True, area="13/13|首领", saw=None):
    R = _R()
    monkeypatch.setattr(R, "_in_battle_now", lambda: in_battle, raising=False)
    monkeypatch.setattr(R, "_door_lock_state", lambda bgr=None: (door, None), raising=False)
    monkeypatch.setattr(R, "_see_enemy", lambda *a, **k: see, raising=False)
    monkeypatch.setattr(R, "_see_enemy_fast", lambda *a, **k: see, raising=False)
    monkeypatch.setattr(R, "_probe_enemy_by_z", lambda *a, **k: probe, raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: area, raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "首领"), raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda: "(13/13)第三位面-首领", raising=False)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_left_click", _Stub(), raising=False)
    monkeypatch.setattr(R, "_log_battle_toggles", _Stub(""), raising=False)
    monkeypatch.setattr(R, "_enemy_info_open", lambda *a, **k: False, raising=False)
    # ★ 2026-12-22：测试隔离 —— auto 按键改空操作（否则走位循环会真的往游戏发 z / w）
    try:
        from sr_od.app.div_uni.m7a_compat import auto as _auto
        monkeypatch.setattr(_auto, "press_key", lambda *a, **k: True, raising=False)
        monkeypatch.setattr(_auto, "press_key_down", lambda *a, **k: True, raising=False)
        monkeypatch.setattr(_auto, "press_key_up", lambda *a, **k: True, raising=False)
    except Exception:  # noqa: BLE001
        pass
    monkeypatch.setattr(R, "_close_enemy_info", _Stub(), raising=False)
    monkeypatch.setattr(R, "_check_attack_enabled", lambda: attack, raising=False)
    monkeypatch.setattr(R, "_load_engage_tried", lambda: set(), raising=False)
    monkeypatch.setattr(R, "_save_engage_tried", _Stub(), raising=False)
    monkeypatch.setattr(R, "_save_no_target_areas", _Stub(), raising=False)
    try:
        from sr_od.app.div_uni.m7a_port import move_policy as MP

        monkeypatch.setattr(MP, "move_allowed", lambda *a, **k: move_ok, raising=False)
    except Exception:  # noqa: BLE001
        pass
    # 清空"无敌人"记忆，保证首进分支可测
    R._ENGAGE_NO_TARGET_AREAS.clear()
    R._ENGAGE_TRIED_AREAS.clear()
    # 「刚见过睁眼门」记忆与流程序号每例清空（2026-12-22 C；跨例污染会让门态判决走 hold 分支）
    R._DOOR_SEEN_OPEN.clear()
    monkeypatch.setattr(R, "_FLOW_SEQ", 0, raising=False)
    return R


def test_battle_step_already_in_battle(monkeypatch):
    R = _battle_step_env(monkeypatch, in_battle=True)
    assert "已在战斗中" in R._battle_step()


def test_battle_step_door_open_hands_off(monkeypatch):
    R = _battle_step_env(monkeypatch, door="open")
    assert "交给走门分支" in R._battle_step()


def test_battle_step_settle_report_hands_off(monkeypatch):
    """2026-12-22 run52：结算报告页上 _battle_step 必须立刻交回（不去走位/开怪）。"""
    R = _battle_step_env(monkeypatch, door="closed")
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "settle_report", raising=False)
    assert "settle_report" in R._battle_step()


def test_battle_step_screen_kind_error_is_ignored(monkeypatch):
    """_screen_kind 出错（如帧异常）不许影响 _battle_step：吞掉异常继续正常流程。"""
    R = _battle_step_env(monkeypatch, door="open")

    def _boom(*a, **k):
        raise RuntimeError("frame bad")

    monkeypatch.setattr(R, "_screen_kind", _boom, raising=False)
    assert "交给走门分支" in R._battle_step()


def test_battle_step_no_enemy_walks_and_does_not_mark_no_target(monkeypatch):
    """★ 2026-12-17 新契约：门没睁眼 ⇒ 怪还在；看不见名牌也要走位，且**不落「本区无敌人」**。"""
    R = _battle_step_env(monkeypatch, door="closed", see=False, probe=False)
    out = R._battle_step()
    assert "门还没睁眼" in out, out
    assert "13/13|首领" not in R._ENGAGE_NO_TARGET_AREAS

def test_battle_step_move_denied(monkeypatch):
    R = _battle_step_env(monkeypatch, door="closed", move_ok=False)
    assert "策略拒绝" in R._battle_step()


def test_battle_step_attack_disabled(monkeypatch):
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=False)
    assert "ATTACK_ENABLED" in R._battle_step()


def test_battle_step_engages_when_enemy_visible(monkeypatch):
    """看到敌人 ⇒ 平 A（不抛异常即为通过；今天这里会 UnboundLocalError）。"""
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=True)
    out = R._battle_step()
    assert isinstance(out, str) and out


def test_battle_step_checks_hud_before_click(monkeypatch):
    """2026-12-22 run52 07:12：**平A 前先 `_in_battle_now()`** —— HUD 已出现就一次都不点。"""
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=True)
    st = {"n": 0}

    def _in_bt():
        st["n"] += 1
        return st["n"] >= 2      # 入口那次（没进循环）False；循环头那次 True

    monkeypatch.setattr(R, "_in_battle_now", _in_bt, raising=False)
    click = _Stub()
    monkeypatch.setattr(R, "_left_click", click, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    out = R._battle_step()
    assert click.calls == [], "已确认在战斗时不许再平A：%s" % (out,)
    assert "已确认在战斗中" in out, out


def test_battle_step_hud_check_after_click_when_stage_unchanged(monkeypatch):
    """点后阶段行还读得到（k==key0、没变）⇒ 也要用 HUD 复核进战（run52 残串的同类路径）。"""
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=True)
    st = {"clicked": 0}

    def _in_bt():
        return st["clicked"] >= 1      # 点完第一下 HUD 才出现

    def _click(*a, **k):
        st["clicked"] += 1

    monkeypatch.setattr(R, "_in_battle_now", _in_bt, raising=False)
    monkeypatch.setattr(R, "_left_click", _click, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    out = R._battle_step()
    assert st["clicked"] == 1, "HUD 出现后应立即收手：%s" % (out,)
    assert "开怪成功" in out, out


def test_battle_step_refuses_blind_walk_when_door_seen_recently(monkeypatch):
    """2026-12-22（作者裁 A+C 的 C）：上一步刚见过睁眼门、这步漏检 ⇒ **不盲走**（原地重判）。"""
    R = _battle_step_env(monkeypatch, door=None, see=False, probe=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    R._DOOR_SEEN_OPEN.update({"seq": 9, "area": "13/13|首领"})
    from sr_od.app.div_uni.m7a_compat import auto as _auto

    keys = []
    monkeypatch.setattr(_auto, "press_key_down", lambda k: keys.append(k), raising=False)
    monkeypatch.setattr(_auto, "press_key_up", lambda k: None, raising=False)
    monkeypatch.setattr(_auto, "press_key", lambda *a, **k: None, raising=False)
    out = R._battle_step()
    assert "刚见过睁眼门" in out and "不盲走" in out, out
    assert keys == [], "刚见过门不许盲走（W 都不许按）：%s" % (keys,)


def test_battle_step_blind_walk_resumes_after_hold_budget(monkeypatch):
    """「刚见过门」预算（`_DOOR_SEEN_OPEN_HOLD` 步）用完后照旧走位找怪，不能无限原地重判。"""
    R = _battle_step_env(monkeypatch, door=None, see=True, probe=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    R._DOOR_SEEN_OPEN.update({"seq": 10 - R._DOOR_SEEN_OPEN_HOLD - 1, "area": "13/13|首领"})
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    from sr_od.app.div_uni.m7a_compat import auto as _auto

    monkeypatch.setattr(_auto, "press_key_down", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_auto, "press_key_up", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_auto, "press_key", lambda *a, **k: None, raising=False)
    out = R._battle_step()
    assert "刚见过睁眼门" not in out, out
    assert ("未进战" in out) or ("开怪成功" in out), out


def test_battle_step_door_state_injected(monkeypatch):
    """★ 2026-12-31（优化②）：door_now 传入就直接用（不再做第二遍门检测）。"""
    R = _battle_step_env(monkeypatch, door="open")
    calls = []

    def _fake_lock(*a, **k):
        calls.append(1)
        return "open", None

    monkeypatch.setattr(R, "_door_lock_state", _fake_lock, raising=False)
    out = R._battle_step(door_now="open")
    assert "门已睁眼" in out, out
    assert calls == [], "传了 door_now 不该再调 _door_lock_state"


def test_battle_step_stops_when_screen_changed_after_click(monkeypatch):
    """★ 2026-12-30（优化 15/A2）：点后阶段行读不到（k=None）且没进战 ⇒ 看界面：变了就停止开怪交回主循环。"""
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=True)
    monkeypatch.setattr(R, "_stage_key_frame", lambda: None, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    from sr_od.app.div_uni.m7a_port import ui_flow

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "popup_close", raising=False)
    out = R._battle_step()
    assert "停止开怪交回主循环处理" in out, out
    assert "popup_close" in out, out


def test_battle_step_keeps_going_when_detect_state_in_run(monkeypatch):
    """k=None 但界面仍是 in_run ⇒ 不当成「界面已变」，继续开怪循环。"""
    R = _battle_step_env(monkeypatch, door="closed", see=True, attack=True)
    monkeypatch.setattr(R, "_stage_key_frame", lambda: None, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    from sr_od.app.div_uni.m7a_port import ui_flow

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run", raising=False)
    out = R._battle_step()
    assert "停止开怪交回主循环处理" not in out, out
    assert "未进战" in out, out


# ────────────────────────── _flow_step_once_raw ──────────────────────────


def _flow_env(monkeypatch, *, kind="in_run", stage="(13/13)第三位面-首领",
              events=(), door="open", prompt="", battle="确认有敌人 ⇒ 平A"):
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: kind, raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda: stage, raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "首领"), raising=False)
    monkeypatch.setattr(R, "_enumerate_events", lambda *a, **k: list(events), raising=False)
    monkeypatch.setattr(R, "_door_lock_state", lambda bgr=None: (door, ((1500, 500), (1900, 1400))),
                        raising=False)
    monkeypatch.setattr(R, "_prompt_label", lambda: prompt, raising=False)
    monkeypatch.setattr(R, "_prompt_label_ours", lambda: prompt, raising=False)
    monkeypatch.setattr(R, "_battle_step", lambda *a, **k: battle, raising=False)
    monkeypatch.setattr(R, "_in_battle_now", lambda: False, raising=False)
    monkeypatch.setattr(R, "_decide", _Stub(), raising=False)
    monkeypatch.setattr(R, "_rotate_feature_to_center", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(R, "_mouse_move_rel", _Stub(), raising=False)
    monkeypatch.setattr(R, "_send_key_raw", _Stub(True), raising=False)
    monkeypatch.setattr(R, "_press_f_series", _Stub(True), raising=False)
    monkeypatch.setattr(R, "_search_two_rounds", _Stub(False), raising=False)
    monkeypatch.setattr(R, "_load_blind_walk", lambda: {}, raising=False)
    monkeypatch.setattr(R, "_save_blind_walk", _Stub(), raising=False)
    monkeypatch.setattr(R, "_load_search_counts", lambda: {}, raising=False)
    monkeypatch.setattr(R, "_save_search_counts", _Stub(), raising=False)
    R._SEARCH_COUNT.clear() if hasattr(R, "_SEARCH_COUNT") else None
    R._ENGAGE_NO_TARGET_AREAS.clear()
    R._DOOR_SEEN_OPEN.clear()
    monkeypatch.setattr(R, "_FLOW_SEQ", 0, raising=False)
    return R


def test_flow_no_frame(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: None, raising=False)
    assert "抓帧失败" in R._flow_step_once_raw()


def test_flow_unknown_is_fail_closed(monkeypatch):
    R = _flow_env(monkeypatch, kind="unknown")
    out = R._flow_step_once_raw()
    assert "不动作" in out or "unknown" in out


def test_flow_in_battle_observes(monkeypatch):
    R = _flow_env(monkeypatch)
    monkeypatch.setattr(R, "_in_battle_now", lambda: True, raising=False)
    out = R._flow_step_once_raw()
    assert "战斗" in out


def test_flow_door_open_walks(monkeypatch):
    R = _flow_env(monkeypatch, door="open")
    out = R._flow_step_once_raw()
    assert isinstance(out, str) and out


def test_flow_door_walk_stall_sidesteps(monkeypatch):
    """2026-12-31（作者 A）：走门分支被挡（门宽连续 2 步不变）⇒ 左右交替侧移绕开。

    实机 12:51:58~12:53:06 财富区 8/13：睁眼门宽 294 不变 ×10 步（F 提示='贵重战利品' 挡在前面），
    旧逻辑原地 W 到卡住 129s ⇒ 强制重置。现在连续 2 步门宽不变 ⇒ 侧移 0.45s 绕开。
    """
    R = _flow_env(monkeypatch, kind="in_run", stage="(8/13)第二位面-财富", door="open", events=())
    box = ((1773, 500), (2067, 900))          # 门宽 294、居中 cx=1920
    monkeypatch.setattr(R, "_door_state_stable", lambda *a, **k: ("open", box, "stub"), raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "8/13|财富", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("8", "13", "", "财富"), raising=False)
    walked = []
    strafed = []
    monkeypatch.setattr(R, "_door_walk_step", lambda *a, **k: walked.append(a) or int(a[1]), raising=False)
    monkeypatch.setattr(R, "_strafe_checked", lambda *a, **k: strafed.append(a) or True, raising=False)
    R._DOOR_WALK_STALL.clear()
    outs = [R._flow_step_once_raw() for _ in range(3)]
    assert "走一步" in outs[0], outs[0]
    assert "走一步" in outs[1], outs[1]
    assert "被挡" in outs[2] and "侧移" in outs[2], outs[2]
    assert strafed and strafed[0][0] == "d", strafed


def test_flow_blind_walk_branch(monkeypatch):
    """门态 closed/unknown + 无事件 ⇒ 盲走分支（今天新加的分支，必须被执行一次）。"""
    R = _flow_env(monkeypatch, door="unknown", events=())
    out = R._flow_step_once_raw()
    assert isinstance(out, str) and out



def test_flow_blind_walk_graded_step(monkeypatch):
    """盲走按门宽分级（门宽 400 ⇒ W 1.40s；2026-12-21 全线×2）；真的进入盲走+走一步分支。"""
    R = _flow_env(monkeypatch, door="unknown", events=())
    monkeypatch.setattr(R, "_door_state_stable", lambda *a, **k: ("unknown", ((1500, 500), (1900, 1400)), "stub"), raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "13/13|商店", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "商店"), raising=False)
    monkeypatch.setattr(R, "_find_event_titles", lambda *a, **k: [], raising=False)
    out = R._flow_step_once_raw()
    assert "盲走第 1/" in out and "W 1.40s" in out, out


def test_flow_hold_when_door_seen_recently(monkeypatch):
    """2026-12-22（作者裁 C）：门态 unknown/closed 但刚见过睁眼门（预算内）⇒ **不盲走**，原地重判。"""
    R = _flow_env(monkeypatch, door="unknown", events=())
    monkeypatch.setattr(R, "_door_state_stable", lambda *a, **k: ("unknown", None, "stub"), raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "13/13|商店", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "商店"), raising=False)
    monkeypatch.setattr(R, "_find_event_titles", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    R._DOOR_SEEN_OPEN.update({"seq": 9, "area": "13/13|商店"})
    walked = []
    monkeypatch.setattr(R, "_door_walk_step", lambda *a, **k: walked.append(a), raising=False)
    out = R._flow_step_once_raw()
    assert "刚见过睁眼门" in out and "不盲走" in out, out
    assert walked == [], "刚见过门不许盲走：%s" % (walked,)


def test_flow_blind_walk_resumes_after_hold_budget(monkeypatch):
    R = _flow_env(monkeypatch, door="unknown", events=())
    monkeypatch.setattr(R, "_door_state_stable", lambda *a, **k: ("unknown", None, "stub"), raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "13/13|商店", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "商店"), raising=False)
    monkeypatch.setattr(R, "_find_event_titles", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 20, raising=False)
    R._DOOR_SEEN_OPEN.update({"seq": 20 - R._DOOR_SEEN_OPEN_HOLD - 1, "area": "13/13|商店"})
    out = R._flow_step_once_raw()
    assert "刚见过睁眼门" not in out, out
    assert "盲走第" in out, out


def test_flow_talent_recruit_branch(monkeypatch):
    """2026-12-31（作者）：人才管理阶段·招聘阶段分支（读 3 张区域卡 → 站点优先级 → 确认）。"""
    R = _flow_env(monkeypatch, kind="talent_recruit", stage="")
    calls = []

    def _fake_tl():
        calls.append(1)
        return True, "候选=['战斗', '财富', '铸造'] ⇒ 选 战斗（rank=3）→ 确认"

    monkeypatch.setattr(R, "_handle_talent_recruit", _fake_tl, raising=False)
    out = R._flow_step_once_raw()
    assert "talent_recruit" in out and "选 战斗" in out, out
    assert calls == [1], calls


# ────────────────────────── _handle_event_ui ──────────────────────────


def test_event_ui_done_when_stage_back(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_handle_choice_page", lambda: False, raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "event_panel", raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda: "(10/13)第三位面-事件", raising=False)
    monkeypatch.setattr(R, "_decide", _Stub(), raising=False)
    assert R._handle_event_ui() is True


def test_event_ui_picks_option_branch(monkeypatch):
    """选项页：_event_options_right 有值 ⇒ 走选项（今天改动的主分支）。"""
    R = _R()
    monkeypatch.setattr(R, "_handle_choice_page", lambda: False, raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "event_panel", raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda: "", raising=False)
    monkeypatch.setattr(R, "_panel_sig", lambda *a, **k: (1.0, 2.0), raising=False)
    monkeypatch.setattr(R, "_sig_diff", lambda a, b: 0.0, raising=False)
    monkeypatch.setattr(R, "_event_options_right",
                        lambda: [(0.8, 0.3, "❇选项一"), (0.8, 0.6, "❇选项二")], raising=False)
    monkeypatch.setattr(R, "_event_option_pick", lambda *a, **k: (True, "选了第 2 项"), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", _Stub(True), raising=False)
    monkeypatch.setattr(R, "_find_text_pos", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_decide", _Stub(), raising=False)
    out = R._handle_event_ui(max_pages=2)
    assert isinstance(out, bool)

def test_flow_lobby_reads_weekly_and_claims(monkeypatch):
    """大厅分支：读本周积分 + 已满时触发领奖（2026-12-14 新增，必须有覆盖）。"""
    R = _flow_env(monkeypatch, kind="du_home", stage="")

    class _WS:
        @staticmethod
        def log_once(rows=None):
            return "本周积分=18000/18000（已满）"

        @staticmethod
        def is_weekly_capped(rows=None):
            return True

    calls = []

    class _WC:
        @staticmethod
        def claim_weekly_rewards(dry=False):
            calls.append(dry)
            return True, "已领取"

    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_score", _WS, raising=False)
    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_claim", _WC, raising=False)
    monkeypatch.setattr(R, "_ws_claim_tried", [False], raising=False)
    out = R._flow_step_once_raw()
    assert "大厅" in out and "本周积分" in out
    assert calls == [False], "已满时必须触发一次领奖"

def test_walk_checked_large_shift_counts_as_moved(monkeypatch):
    """★ 2026-12-14：走路验证与侧移**同口径** —— 位移大就算动了。

    真机实测：夜城纹理让 resp=0.04，但画面平移 169px；旧写法要求 resp≥0.15
    才给正向加分 ⇒ 真走了也判「被挡」。
    """
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_sig", lambda *a, **k: [10], raising=False)   # 指纹（列表）
    monkeypatch.setattr(R, "_sig_diff", lambda a, b: 0.40, raising=False)        # 低价整屏差
    monkeypatch.setattr(R, "_frame_shift", lambda a, b: (-169.0, 8.0, 0.04), raising=False)
    monkeypatch.setattr(R, "_decide", _Stub(), raising=False)

    class _Auto:
        @staticmethod
        def press_key_down(*a, **k):
            return None

        @staticmethod
        def press_key_up(*a, **k):
            return None

    monkeypatch.setattr("sr_od.app.div_uni.m7a_compat.auto", _Auto, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None, raising=False)
    assert R._walk_checked(0.3) is True


def test_walk_checked_veto_only_on_high_confidence(monkeypatch):
    """没位移但有高置信度 ⇒ 判被挡（原意保留）。"""
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_sig", lambda *a, **k: [10], raising=False)
    monkeypatch.setattr(R, "_sig_diff", lambda a, b: 0.40, raising=False)
    monkeypatch.setattr(R, "_frame_shift", lambda a, b: (0.2, 0.1, 0.9), raising=False)
    monkeypatch.setattr(R, "_decide", _Stub(), raising=False)

    class _Auto:
        @staticmethod
        def press_key_down(*a, **k):
            return None

        @staticmethod
        def press_key_up(*a, **k):
            return None

    monkeypatch.setattr("sr_od.app.div_uni.m7a_compat.auto", _Auto, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None, raising=False)
    assert R._walk_checked(0.3) is False

# ────────────────────────── _retreat_to_entrance ──────────────────────────


def test_retreat_does_not_turn_anymore():
    """★ 作者 2026-11-29 裁决：「脱困只适用于中间有障碍物挡住一下；掉头不如直接重置」。

    所以 `_retreat_to_entrance` 里**不许**再有「偏 35° 再试」的转身动作
    （那两句原本躺在 `return False` 之后，是死代码，2026-12-14 清掉）。
    """
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _retreat_to_entrance")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "retreat_turn" not in body, "脱困里不许再转身（死代码已按裁决删除）"
    assert "直接重置位置" in body, "脱困必须走「直接重置位置」这条路"


def test_see_enemy_fast_only_is_documented_deliberate():
    """`_see_enemy(fast_only=...)` 故意忽略该参数（模板没区分度 ⇒ 必须走 OCR）。

    这不许被"顺手修成"真 fast-only：2026-11-29 13:0x 删掉 `if fast_only: return False`
    的原因写在注释里（真怪在眼前时判 False）。本条把"注释还在"钉住。
    """
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _see_enemy(")
    body = src[i:i + 1800]
    assert "删掉 `if fast_only: return False`" in body
    assert "必须**走 OCR" in body or "必须走 OCR" in body

# ────────────────────────── 进战判据 / 平A坐标 ──────────────────────────


def test_entered_battle_requires_evidence(monkeypatch):
    """★ 2026-12-14 事故：平A 后 OCR 抖成 None ⇒ 旧判据当场报「开怪成功」，怪其实没打。

    新判据：`k` 读不到时必须用战斗 UI（`_in_battle_now`）复核。
    """
    R = _R()
    key0 = ("1", "13", "?", "战斗")

    # 1) 内容变了 ⇒ 进战
    assert R._entered_battle(key0, ("1", "13", "?", "战斗2")) is True
    # 2) 内容没变 ⇒ 没进战
    assert R._entered_battle(key0, key0) is False
    # 3) 读不到 + 战斗 UI 没出现 ⇒ 没进战（这就是那天的假成功）
    monkeypatch.setattr(R, "_in_battle_now", lambda: False, raising=False)
    assert R._entered_battle(key0, None) is False
    # 4) 读不到 + 战斗 UI 真的出现了 ⇒ 才算进战
    monkeypatch.setattr(R, "_in_battle_now", lambda: True, raising=False)
    assert R._entered_battle(key0, None) is True
    # 5) 一开始就读不到 ⇒ 无法比较，不算进战
    assert R._entered_battle(None, None) is False


def test_attack_cursor_moves_to_screen_centre():
    """平A 前把光标挪到**画面中间**。

    ★ 2026-12-15：原来用 auto.mouse_move/click(REF_CX, REF_H//2) = (1920,1080)。
      装 bridge 时 auto.* 吃**标准 1920×1080** 坐标 ⇒ (1920,1080) 越界
      （连续跑日志每次开怪前都报「鼠标移动越界（非游戏窗口区域）: (1920, 1080)」）。
      现在统一走 `_park_cursor_mid()` / `_send_click_norm(0.5, 0.5)`（帧中心物理像素）。
    """
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "REF_W * 9 // 16" not in src, "旧写法 y=2160 越界（实测「鼠标移动越界 (1920, 2160)」）"
    assert "mouse_move(REF_CX, REF_H // 2)" not in src, "不许再把 4K 参考坐标传给 auto.mouse_move"
    assert "mouse_click(REF_CX, REF_H // 2)" not in src, "同上（auto.mouse_click 也吃标准坐标）"
    assert "auto.mouse_move(REF_CX" not in src and "auto.mouse_click(REF_CX" not in src
    assert "_park_cursor_mid()" in src, "平A 前挪光标必须用帧中心（物理像素）"
    assert "def _park_cursor_mid" in src
    assert "_send_click_norm(0.5, 0.5)" in src

# ────────────────────────── 敌方信息面板（状态机新状态） ──────────────────────────


def test_enemy_info_is_a_state():
    """★ 2026-12-14（作者：「那个面板也加入状态机呗」）。

    「敌方信息」面板会**遮住左上阶段行** ⇒ 旧逻辑把"读不到阶段行"当"进战成功"，
    表现为：怪没打、门没开、转圈找门死循环。现在是独立状态 + ESC 关面板。
    """
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert '"enemy_info"' in src
    # 判据必须在 in_run 之前（否则先被判成局内）
    i_enemy = src.index('if "敌方信息" in _JOIN or "敌人信息" in _JOIN:')
    i_inrun = src.index('_stage_hit = _frame_region_has(RESET_CROP_STAGE')
    assert i_enemy > i_inrun, "enemy_info 判据必须排在阶段行判定之后但返回之前（见源码注释）"


def test_enemy_info_state_in_ui_flow_tables():
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    rows = [r for r in F.STEPS if r[0] == "enemy_info"]
    exit_rows = [r for r in F.EXIT if r[0] == "enemy_info"]
    assert rows or exit_rows, "STEPS/EXIT 里必须有 enemy_info"
    row = (rows or exit_rows)[0]
    assert row[2] == ("close_enemy_info",), "动作必须是关面板"
    assert F.classify("敌方信息|详情|技能|第1波|等级86") == "enemy_info"
    assert F.classify("(10/13)第三位面-事件|状态效果") == "in_run"

# ────────────────────────── 站点卡：读卡名 + 优先级 ──────────────────────────


def test_station_cards_parsed_from_rows():
    """卡名从 OCR 行里读（不再是"名字→固定坐标"的盲点）。

    卡面文字带用**实测值** 0.55~0.80（2026-12-01 量过：三张卡的类型文字在 ry≈0.70）。
    """
    R = _R()
    rows = [("精英", 0.25, 0.70), ("战斗", 0.50, 0.70), ("冒险", 0.75, 0.70),
            ("说明正文", 0.50, 0.30)]
    cards = R._station_cards_from_rows(rows)
    assert [c[0] for c in cards] == ["精英", "战斗", "冒险"], "必须按 x 从左到右排序"
    assert all(0.55 <= c[2] <= 0.80 for c in cards), "只取卡面文字带"


def test_station_pick_uses_policy_not_hardcoded_points():
    """★ 事故（2026-12-14 2/13 进冒险）：旧实现按「战斗→精英→商店」的**固定坐标**连点三下，
    最后一次点击生效 ⇒ 抽到哪张算哪张。现在必须**先读卡名**、走 station_policy。

    ⚠️ 2026-12-14 FMEA M1：`_pick_station`（盲点版）已删除，唯一实现是 `_handle_station_select`。
    """
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _handle_station_select(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "_station_cards_from_rows(" in body, "必须读卡名"
    assert "best_of(" in body, "必须走唯一实现 station_policy"
    assert "STATION_CARD_POINTS" not in body, "不许再用「名字→固定坐标」的盲点表"
    assert "for name in prefer" not in body, "不许再把三张卡全点一遍"


def test_pick_station_duplicate_is_gone():
    """FMEA M1：盲点版 `_pick_station` 已删除；`_our_loop` 的站点分支调唯一实现。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "def _pick_station(" not in src, "不许再留第二份选卡实现"
    i = src.index("def _our_loop(")
    j = src.index("\ndef ", i + 10)
    loop = src[i:j]
    assert "_handle_station_select()" in loop, "连续跑的站点分支必须调唯一实现"


def test_station_pick_has_post_assertion():
    """FMEA M3：选完卡必须校验「下一区类型在清单里」，否则报 BLOCKED_UNSUPPORTED_AREA。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _handle_station_select(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "BLOCKED_UNSUPPORTED_AREA" in body
    assert "_is_known_area(" in body
    assert "_stage_key()" in body


def test_station_policy_has_adventure_last():
    """作者 2026-12-14：「冒险放在异常后面」。"""
    from sr_od.app.div_uni.m7a_port import station_policy as SP
    order = list(SP.STATION_PRIORITY)
    assert order[-1] == "冒险", "冒险必须排最后"
    assert order[-2] == "异常", "异常必须紧挨在冒险之前"
    assert SP.rank("冒险") > SP.rank("异常")
    assert not SP.is_fixed("冒险"), "冒险不是固定区域"


def test_station_policy_adventure_lowest_priority():
    """有别的可选时不会挑冒险；只剩冒险时才选它。"""
    from sr_od.app.div_uni.m7a_port import station_policy as SP
    assert SP.best_of(["冒险", "异常"]) == "异常"
    assert SP.best_of(["冒险", "战斗"]) == "战斗"
    assert SP.best_of(["冒险"]) == "冒险"
    # 固定区域仍然优先于一切
    assert SP.best_of(["冒险", "首领"]) == "首领"

def test_flow_choice_detail_collapses_overlay(monkeypatch):
    """2026-12-22（run52 ×2）：选择页「拥有祝福/方程」详情浮层 ⇒ 点「收起」回到选择页。"""
    R = _flow_env(monkeypatch, kind="choice_detail")
    clicks = []
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda *a, **k: [("收起", 0.95, 0.29)], raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)) or True, raising=False)
    monkeypatch.setattr(R, "_screen_kind",
                        lambda *a, **k: "choice_page" if clicks else "choice_detail", raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    out = R._flow_step_once_raw()
    assert "choice_detail" in out and clicks == [(0.95, 0.29)], (out, clicks)
