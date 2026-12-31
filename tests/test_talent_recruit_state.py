# -*- coding: utf-8 -*-
"""2026-12-31（作者同意）：人才管理阶段·招聘阶段（talent_recruit）进状态机。

雪鸮面具等「人才管理」效果，过门选完下一站「确定」后插入的中间页（横幅「招聘阶段，请选择一个区域」
+ 三张区域卡 + 底部「确认」）。旧状态机判 unknown ⇒ 实机 09:29~10:09 空转 40 分钟、274 步。
动作：读 3 张区域卡的区域名 → 按站点卡唯一优先级 station_policy 挑 → 点卡 → 点「确认」→ 进下一站。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

#: 实机帧 3303_100919.jpg 的 OCR 行（_ocr_frame_norm 的输出，归一化坐标）
TALENT_ROWS = [
    ("差分宇宙", 0.073, 0.046), ("查看卡组", 0.937, 0.060),
    ("人才管理阶段", 0.091, 0.073), ("招聘阶段，请选择一个区域", 0.499, 0.126),
    ("战斗", 0.242, 0.514), ("财富", 0.499, 0.515), ("铸造", 0.756, 0.514),
    ("在这个区域中战胜敌人可以获得祝福", 0.235, 0.558),
    ("在这个区域中可以开启宝箱获得大量宇", 0.496, 0.557),
    ("确认", 0.495, 0.897), ("雪鸮面具", 0.056, 0.893),
]


def test_screen_kind_detects_talent(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(TALENT_ROWS))
    monkeypatch.setattr(R, "_ocr_line", lambda *a, **k: "", raising=False)
    assert R._screen_kind(None) == "talent_recruit"


def test_classify_talent():
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    assert UF.classify("差分宇宙|人才管理阶段|招聘阶段，请选择一个区域|战斗|财富|铸造|确认") == "talent_recruit"
    assert UF.classify("招聘阶段|确认") == "talent_recruit"


def test_talent_cards_from_rows():
    from sr_od.app.div_uni.m7a_port import runner as R

    cards = R._talent_cards_from_rows([(t, x, y) for (t, x, y) in TALENT_ROWS])
    assert [c[0] for c in cards] == ["战斗", "财富", "铸造"], cards


def test_best_of_uses_station_priority():
    from sr_od.app.div_uni.m7a_port import station_policy as SP

    assert SP.best_of(["战斗", "财富", "铸造"]) == "战斗"


def test_ui_flow_exit_and_area_state():
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    rows = [r for r in UF.EXIT if r[0] == "talent_recruit"]
    assert rows and rows[0][3] == "in_run", rows
    assert "talent_recruit" in UF.MAIN_NEXT_ALLOW
    assert "talent_recruit" in UF.IN_AREA_STATES
    assert UF.classify("人才管理阶段|确认") == "talent_recruit"


def test_act_pick_talent(monkeypatch):
    from sr_od.app.div_uni.m7a_port import ui_flow as UF, runner as R

    monkeypatch.setattr(R, "_handle_talent_recruit", lambda: (True, "ok"))
    assert UF._act(("pick_talent",)) is True


def test_handle_talent_recruit_picks_by_rank(monkeypatch):
    """走一遍 _handle_talent_recruit：读卡 → 选 战斗 → 点卡 → 点确认 → 界面变了。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    clicks = []
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: object(), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda rx, ry, *a, **k: clicks.append((round(rx, 3), round(ry, 3))))
    states = {"n": 0}

    def _sk(*a, **k):
        states["n"] += 1
        return "talent_recruit" if states["n"] <= 1 else "in_run"

    monkeypatch.setattr(R, "_screen_kind", _sk)
    monkeypatch.setattr(R, "_obs_invalidate", lambda *a, **k: None, raising=False)
    rows = [(t, x, y) for (t, x, y) in TALENT_ROWS]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(rows))
    monkeypatch.setattr(R, "time", R.time)
    ok, why = R._handle_talent_recruit()
    assert ok is True, why
    assert "选 战斗" in why, why
    assert clicks and clicks[0][0] == 0.242, clicks      # 点卡（战斗那列）
    assert clicks[-1][0] == 0.495 and clicks[-1][1] == 0.897, clicks  # 点确认
