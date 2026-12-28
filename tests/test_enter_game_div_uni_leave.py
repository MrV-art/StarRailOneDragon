# -*- coding: utf-8 -*-
"""进入游戏时人在差分宇宙局内 ⇒ 走差分宇宙表驱动「暂离」而不是旧的模拟宇宙链（2026-12-28）。

现象（2026-12-28 09:30 重跑星铁一条龙）：09:32:51 在「进入游戏」阶段连续 4 轮
`指令[ 模拟宇宙 选择祝福 ] 执行失败 返回状态 未识别到祝福` → `指令[ 进入游戏 ] 执行失败` →
`指令[ 一条龙 ] 执行失败`（164.8 s，外层还记成了成功）。
直接原因：重开游戏继承了上次的差分宇宙局内（「选择祝福」页，取证帧
`fail_capture/20261228-093232/frame_04_093230.png`）⇒ `EnterGame.check_sim_uni()` 用旧的
`sim_uni_screen_state.get_sim_uni_screen_state()` 把它认成模拟宇宙 ⇒ 进 `SimUniEnterFight`
（模拟宇宙的祝福 OCR 判据）⇒ 未识别到祝福 ⇒ 进入游戏失败。
根因：`check_sim_uni()` 只看「像模拟宇宙的状态」，没先问差分宇宙自己的状态机。
修：`check_sim_uni()` 里先 `leave_div_uni_if_in_run(screen)`：
  `runner._screen_kind(bgr=screen)` + `ui_flow.is_in_area_state(...)`（闸门 ㉕ 的唯一来源）
  ⇒ 是差分宇宙局内就走 `ui_flow.leave_to_world()`（表驱动：in_run→ESC→暂停→暂离→world，绝不结算）
  ⇒ `round_success(status='大世界')` 接回原「等待画面加载」节点。
离线实测（本次）：该取证帧 `_screen_kind(bgr=frame)` = `choice_page`，`is_in_area_state` = True。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _new_enter_game():
    """只取 EnterGame 的 round_* 逻辑，不构造 SrContext / 不加载 OCR。"""
    from sr_od.operations.enter_game.enter_game import EnterGame

    op = EnterGame.__new__(EnterGame)
    op._after_round_wait = lambda *a, **k: None      # 不真睡（round_retry(wait=2)）
    return op


def test_not_div_uni_returns_none(monkeypatch):
    """不是差分宇宙局内（如真的模拟宇宙页 / 普通画面）⇒ 返回 None，旧逻辑继续走。"""
    from sr_od.app.div_uni.m7a_port import runner as du_runner

    monkeypatch.setattr(du_runner, "_screen_kind", lambda *a, **k: "unknown")
    op = _new_enter_game()
    assert op.leave_div_uni_if_in_run(None) is None


def test_in_area_leaves_via_table_driven(monkeypatch):
    """差分宇宙局内（选择页/覆盖层）⇒ 调 ui_flow.leave_to_world()，成功则按「大世界」接回原链。"""
    from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum
    from sr_od.app.div_uni.m7a_port import runner as du_runner
    from sr_od.app.div_uni.m7a_port import ui_flow as du_flow

    monkeypatch.setattr(du_runner, "_screen_kind", lambda *a, **k: "choice_page")
    calls = []

    def fake_leave(*_a, **_k):
        calls.append(1)
        return True, "world"

    monkeypatch.setattr(du_flow, "leave_to_world", fake_leave)
    op = _new_enter_game()
    r = op.leave_div_uni_if_in_run(None)
    assert calls == [1], "必须是差分宇宙唯一的表驱动退场实现 ui_flow.leave_to_world()"
    assert r.result == OperationRoundResultEnum.SUCCESS
    assert r.status == "大世界", "状态必须是「大世界」才能走到 @node_from(画面识别, 大世界) → 等待画面加载"


def test_leave_failure_retries_not_success(monkeypatch):
    """暂离失败（如 IN_BATTLE）⇒ RETRY，不许报成功/直接放弃。"""
    from one_dragon.base.operation.operation_round_result import OperationRoundResultEnum
    from sr_od.app.div_uni.m7a_port import runner as du_runner
    from sr_od.app.div_uni.m7a_port import ui_flow as du_flow

    monkeypatch.setattr(du_runner, "_screen_kind", lambda *a, **k: "in_run")
    monkeypatch.setattr(du_flow, "leave_to_world", lambda *a, **k: (False, "IN_BATTLE"))
    op = _new_enter_game()
    r = op.leave_div_uni_if_in_run(None)
    assert r.result == OperationRoundResultEnum.RETRY
    assert "IN_BATTLE" in (r.status or "")


def test_wiring_div_uni_check_runs_before_sim_uni_chain():
    """check_sim_uni 里必须先问差分宇宙，再退旧的 SimUniEnterFight（顺序错了等于没修）。"""
    src = (ROOT / "src" / "sr_od" / "operations" / "enter_game" / "enter_game.py").read_text(encoding="utf-8")
    i_div = src.index("div_uni_result = self.leave_div_uni_if_in_run(screen)")
    i_sim = src.index("op = SimUniEnterFight(self.ctx)")
    assert i_div < i_sim
