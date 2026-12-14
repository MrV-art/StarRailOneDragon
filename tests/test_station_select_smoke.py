# -*- coding: utf-8 -*-
"""`_handle_station_select` 冒烟（打桩，不碰游戏）+ 闸门 ㉚ 名单 M4。

覆盖 4 条分支：
    · 读不到卡名 ⇒ 不盲点
    · 正常路径：选最优卡 → 点「确定」→ 界面消失 + 区域已知 ⇒ True
    · 找不到「确定」⇒ False（说清原因）
    · 选了但区域**不在清单**（冒险之类）⇒ BLOCKED_UNSUPPORTED_AREA（FMEA M3）
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _stub_env(monkeypatch, cards, *, click_confirm=True, gone=True, stage_area="战斗"):
    R = _R()
    clicks = []

    rows = [(nm, rx, 0.70) for (nm, rx) in cards]
    if click_confirm:
        rows.append(("确定", 0.60, 0.894))
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: ("in_run" if gone else "station_select"),
                        raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", stage_area), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: s in ("战斗", "精英", "空白", "商店", "首领", "休整"),
                        raising=False)
    return R, clicks


def test_no_card_text_means_no_blind_click(monkeypatch):
    """读不到卡名 ⇒ 一次都不点（旧实现会盲点三个坐标）。"""
    R, clicks = _stub_env(monkeypatch, [], click_confirm=False)
    ok, why = R._handle_station_select()
    assert ok is False
    assert "没识别到站点卡类型" in why
    assert clicks == [], "读不到卡名不许点任何东西"


def test_normal_path_picks_best_and_confirms(monkeypatch):
    """候选=[精英, 战斗] ⇒ 战斗优先（空白>商店>战斗>精英）。"""
    R, clicks = _stub_env(monkeypatch, [("精英", 0.25), ("战斗", 0.60)])
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.60, 0.55), "点的是**战斗那张卡**（不是按名字写死的坐标）"
    assert len(clicks) == 2, "还需要点一次「确定」"


def test_missing_confirm_returns_false(monkeypatch):
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], click_confirm=False)
    ok, why = R._handle_station_select()
    assert ok is False and "没找到「确定」" in why


def test_unsupported_area_is_blocked(monkeypatch):
    """FMEA M3：选进了清单外的区域（例如当年级别的「冒险」）⇒ BLOCKED。"""
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], stage_area="冒险")
    ok, why = R._handle_station_select()
    assert ok is False
    assert "BLOCKED_UNSUPPORTED_AREA" in why


def test_still_on_station_is_false(monkeypatch):
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], gone=False)
    ok, why = R._handle_station_select()
    assert ok is False and "界面仍在" in why
