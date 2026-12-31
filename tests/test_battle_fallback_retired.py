# -*- coding: utf-8 -*-
"""2026-12-31（作者裁定 A，「忒修斯之船」）：战斗区旧回退（battle_fallback → _our_battle_stage）退役。

事故 15:36~15:52（再跑 3 局的第 2 局）：主循环在 `flow_step_once` 返回 `unknown ⇒ fail-closed` 时
回退旧处理器 `_our_battle_stage`；它内部自带一整条链（战斗→走门→`_exit_door_strict`→旧面板链→
重置→SEARCH→M7A 路线→环视）**独占 15 分钟**，主循环回不到 flow_step_once ⇒ 状态机（早就认识
station_select，15:35 还成功选过「首领」）没机会处理「选择下一站」页 ⇒ 死循环。

规矩：旧链出问题就整段退役换状态机，不给旧链打补丁；没出问题的旧链先留着。
退役方式：摘掉主循环里的调用 + 一行日志；旧函数暂不删（可回退）。
"""
from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
RUNNER = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_battle_fallback_retired_from_main_loop():
    src = RUNNER.read_text(encoding="utf-8")
    assert 'handler="battle_fallback"' not in src, "战斗区旧回退应从主循环退役"
    assert 'handler="battle_reread"' not in src, "复读后的战斗区旧回退也应退役"
    i = src.index("# ---- ⑦-old 回退")
    seg = src[i:i + 2600]
    assert "self.process_battle_stage()" not in seg, "主循环不许再调旧战斗区大块处理器"
    assert "self.process_battle_stage_finish()" in seg, "finish 旧回退（没出过问题）先留着"
    assert "self.process_event_stage()" in seg, "event 旧回退（没出过问题）先留着"


def test_our_battle_stage_kept_for_rollback():
    src = RUNNER.read_text(encoding="utf-8")
    assert "def _our_battle_stage(self):" in src, "旧函数暂不删（只摘调用，可回退）"
