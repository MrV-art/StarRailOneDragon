# -*- coding: utf-8 -*-
"""「返回普通大世界」必须**先认自己的状态机起始节点**（2026-12-15 事故）。

实机（2026-12-15 04:06 / 06:12 各 1800s 超时）：
  一条龙 → 进入游戏（游戏停在 差分宇宙 2/13 冒险·抓扑满挑战）→ `返回普通大世界`
  → 旧代码**先**看「模拟宇宙·大世界返回按钮」→ 在 ⇒ `get_level_type()` 命中「位面」
  → 判成「模拟宇宙关卡」→ `SimUniExit(temporarily_leave=True)`
  → 在浮层上只会在 `打开菜单 ↔ 点击结算` 之间死循环。
  而我们的表驱动暂离（`_du_detect_state()` → `div_uni_in_run()` → `leave_to_world()`）
  排在它**后面**，永远走不到。

修：**把起始节点识别放到最前面** —— 认出就交给 `ui_flow` 的 EXIT 表按流程走到 world。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FILE = ROOT / "src" / "sr_od" / "operations" / "back_to_normal_world_plus.py"


def _src() -> str:
    return FILE.read_text(encoding="utf-8")


def _checkscreen_body() -> str:
    src = _src()
    i = src.index("def check_screen")
    j = src.index("    def ", i + 10) if "    def " in src[i + 10:] else len(src)
    return src[i:j]


def test_du_state_is_detected_before_sim_universe():
    """`_du_detect_state()` 必须在「模拟宇宙」那一套判定**之前**。"""
    body = _checkscreen_body()
    assert "_du_detect_state()" in body
    i_du = body.index("_du_detect_state()")
    assert i_du < body.index("大世界返回按钮"), "差分宇宙识别被 模拟宇宙 判定抢跑了"
    assert i_du < body.index("get_level_type"), "差分宇宙识别被 模拟宇宙 关卡判定抢跑了"
    assert i_du < body.index("SimUniExit") if "SimUniExit" in body else True


def test_flow_states_cover_all_du_states():
    """`_DU_FLOW_STATES` 要覆盖「能交给状态机」的差分宇宙状态。"""
    from sr_od.operations.back_to_normal_world_plus import _DU_FLOW_STATES

    for st in ("in_run", "pause", "adventure_exit", "settle_report", "choice", "station",
               "popup_close", "enemy_info", "du_mode_select", "du_confirm",
               "du_tab", "fenxiang", "guide", "menu"):
        assert st in _DU_FLOW_STATES, st
    # du_home 单独走大厅退出；world/unknown 不接（保留原逻辑）
    assert "du_home" not in _DU_FLOW_STATES
    assert "world" not in _DU_FLOW_STATES
    assert "unknown" not in _DU_FLOW_STATES


def test_du_states_all_exist_in_ui_flow_tables():
    """交给状态机的状态，必须真的在 ui_flow 的 EXIT 表里（能走到 world）。"""
    from sr_od.app.div_uni.m7a_port import ui_flow as F
    from sr_od.operations.back_to_normal_world_plus import _DU_FLOW_STATES

    exit_states = {r[0] for r in F.EXIT}
    missing = _DU_FLOW_STATES - exit_states
    assert not missing, f"这些状态交过去也走不了：{sorted(missing)}"
