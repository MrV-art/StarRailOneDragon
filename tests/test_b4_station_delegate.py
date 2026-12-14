# -*- coding: utf-8 -*-
"""B4 回归：选站点卡委托新实现；固定站点（首领/休整）必须单选，不进优先级比较。

作者 2026-12-11 两句话定下规则：
  · 「首领和休整都是固定的 ⇒ 遇到这个区域只会有一张站点卡可选」
  · 非固定区域的顺序以 `station_policy.STATION_PRIORITY`（新表）为准。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SRC = _ROOT / "src/sr_od/app/div_uni/div_uni_auto.py"


def _auto():
    sys.path.insert(0, str(_ROOT / "src/sr_od/app/div_uni"))
    import div_uni_auto

    return div_uni_auto


def _sp():
    from sr_od.app.div_uni.m7a_port import station_policy

    return station_policy


def test_switch_defaults_on():
    A = _auto()
    assert A.USE_NEW_STATION_PICK is True


def test_pick_station_delegates_to_ui_flow(monkeypatch):
    A = _auto()
    called = {}

    def fake_act(action):
        called["action"] = action
        return True

    monkeypatch.setattr(A, "USE_NEW_STATION_PICK", True, raising=False)
    monkeypatch.setattr(A, "reset_technique_flag", lambda: None, raising=False)

    import sr_od.app.div_uni.m7a_port.ui_flow as UF

    monkeypatch.setattr(UF, "_act", fake_act, raising=False)
    assert A.pick_station() is True
    assert called["action"] == ("pick_station",), f"应委托 ui_flow，实际 {called}"


def test_switch_off_uses_legacy(monkeypatch):
    A = _auto()
    monkeypatch.setattr(A, "USE_NEW_STATION_PICK", False, raising=False)
    hits = []
    monkeypatch.setattr(A, "_pick_station_legacy", lambda: hits.append(1) or True, raising=False)
    assert A.pick_station() is True
    assert hits, "开关关掉时必须走旧实现"


def test_fixed_stations_are_single_choice():
    SP = _sp()
    assert SP.FIXED_STATIONS == ("首领", "休整")
    # 单卡场景：直接选中，与优先级无关
    assert SP.best_of(["首领"]) == "首领"
    assert SP.best_of(["休整"]) == "休整"
    # 固定站点与其它类型同屏（理论上不出现）时，仍优先选固定站点
    assert SP.best_of(["休整", "空白"]) == "休整"


def test_fixed_not_in_priority_table():
    SP = _sp()
    assert "首领" not in SP.STATION_PRIORITY
    assert "休整" not in SP.STATION_PRIORITY


def test_priority_order_matches_new_table():
    """作者裁决 B：非固定区域以新表为准。

    ★ 2026-12-14（作者追加）：「冒险」排在**异常之后**（最不优先）。
      它此前完全不在表里 —— `rank()` 落到兜底 12 与固定区域同分，
      再叠上「选卡不读卡面」的盲点，2/13 就进了冒险区 ⇒ 烧掉 70 分钟。
    """
    SP = _sp()
    assert SP.STATION_PRIORITY == (
        "空白", "商店", "战斗", "精英", "奇遇", "铸造", "财富", "奖励", "事件", "遭遇", "异常", "冒险")
    # 多卡：铸造 先于 事件
    assert SP.best_of(["事件", "铸造"]) == "铸造"
    assert SP.best_of(["奖励", "财富"]) == "财富"
    assert SP.best_of(["战斗", "奇遇"]) == "战斗"
    # 冒险垫底：有异常就不选冒险
    assert SP.best_of(["冒险", "异常"]) == "异常"


def test_legacy_pref_marked_deprecated():
    """旧 PREF 表必须明确标废弃，防止有人再往里加规则。"""
    src = SRC.read_text(encoding="utf-8")
    i = src.index("def _pick_station_legacy")
    block = src[i:i + 900]
    assert "废弃" in block, "旧实现里必须写明 PREF 已废弃"
    assert "station_policy" in block, "旧实现也要用 station_policy 选卡"
