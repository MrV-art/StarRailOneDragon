# -*- coding: utf-8 -*-
"""G2（2026-12-16）：`check_title()` 的站点/事件收口 + 站点**重抽**规则。

作者 2026-12-16：
- 重抽：「如果没有战斗类以及更高优先级的站点卡，那就重抽，最后重抽次数用尽就按我们的优先级选」
- 事件「离开」：不处理（「假如真的遇到离开，那就会出现卡点，到时再处理」）
- 「选择站点卡」（删除/变空白页，图之/囧之面具）= 另一界面，**不委托**，保留 M7A
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
DIVU = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "divergent_universe.py"


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


# ---------------- 重抽规则（纯函数）----------------

def test_redraw_when_no_fight_class_or_better():
    R = _R()
    w = R._station_wants_redraw
    # 有 战斗/精英 或 空白/商店 ⇒ 不重抽
    assert w(["战斗", "事件", "铸造"]) is False
    assert w(["精英", "事件"]) is False
    assert w(["空白", "事件"]) is False
    assert w(["商店", "事件"]) is False
    assert w(["转化", "事件"]) is False, "新增战斗类「转化」也不重抽（2026-12-18）"
    # 固定区（首领/休整）出现就只能选 ⇒ 不重抽
    assert w(["首领", "事件"]) is False
    assert w(["休整"]) is False
    # 全是 战斗类以下 ⇒ 重抽
    assert w(["事件", "铸造", "财富"]) is True
    assert w(["冒险", "遭遇", "异常"]) is True
    # 读不到候选 ⇒ 不重抽（交给上层报失败）
    assert w([]) is False
    assert w(None) is False


def test_station_select_has_redraw_loop():
    src = RUNNER.read_text(encoding="utf-8")
    i = src.index("def _handle_station_select(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "_station_wants_redraw(names)" in body, "必须用作者规则判要不要重抽"
    assert "重抽" in body and "无法重抽" in body, "次数用尽（重抽0/当前无法重抽）要停下"
    assert "_send_click_norm(0.389, 0.896)" in body, "重抽按钮几何（M7A 实测）"
    assert "for _rd_i in range(5)" in body, "重抽要有上限（≤5 轮）"
    assert "按优先级选" in body, "次数用尽后按优先级选"


# ---------------- check_title 委托 ----------------

def test_check_title_delegates_station_and_event():
    src = DIVU.read_text(encoding="utf-8")
    i = src.index("def check_title(self, only_legacy")
    j = src.index("\n    def ", i + 10)
    body = src[i:j]
    assert "_R_next._handle_station_select()" in body, "选择下一站 → 新实现"
    assert "_R_ev._handle_event_ui()" in body, "事件 → 新实现"
    assert "self.process_next_station()" not in body, "旧 选择下一站 不许再调"
    assert "self.process_event()" not in body, "旧 事件 不许再调"
    assert "self.process_station_card()" in body, "删除/变空白页保留 M7A（不委托）"


def test_deleted_slot_page_kept_recorded():
    """`选择站点卡`（删除/变空白）保留旧实现这件事要在注释里写清楚。"""
    src = DIVU.read_text(encoding="utf-8")
    i = src.index("self.process_station_card()")
    ctx = src[max(0, i - 500): i + 80]
    assert "不委托" in ctx, "保留旧实现的原因（删除/变空白页）要写在旁边"
