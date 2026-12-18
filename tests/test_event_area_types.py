# -*- coding: utf-8 -*-
"""事件区类型集合（runner.EVENT_AREA_TYPES）。

2026-12-18：3/13 铸造区有蓝框事件（截图 debug/shots/zz_after_reset_0.png），
但集合里没有「铸造」⇒ 画框被当假框丢掉 ⇒ 闭眼门+无事件 ⇒ 重置死循环。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_zhuzao_is_event_area():
    from sr_od.app.div_uni.m7a_port import runner as R

    for nm in ("事件", "奖励", "遭遇", "异常", "铸造"):
        assert nm in R.EVENT_AREA_TYPES, nm
    # 战斗/商店/首领/休整 仍不是事件区（防顺手加宽）
    for nm in ("战斗", "精英", "商店", "首领", "休整", "空白"):
        assert nm not in R.EVENT_AREA_TYPES, nm
