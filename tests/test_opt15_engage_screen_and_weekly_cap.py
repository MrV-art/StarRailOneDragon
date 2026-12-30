# -*- coding: utf-8 -*-
"""优化 15（2026-12-30，作者「ab都做」）：

A2 —— `_battle_step` 开怪循环：战斗可能 2~4 秒就打完 ⇒ 检查时画面已是「获得祝福/奖励/选择」页
（k=None 阶段行读不到 + `_in_battle_now()` 读不到 HUD 词）。原来继续点/走 8 次（把奖励页点掉、白记
「连续 8 次未进战」）。现在：k is None 且未判进战时问一下 `ui_flow.detect_state()`，界面变了就
停止开怪、交回主循环。
b —— `weekly_claim`：「背包内×持有数量已达上限」提示框（不是「获得物品」）⇒ 点 X 关掉，
再按「必需档已领」判定（照旧关面板返回成功）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _WC():
    from sr_od.app.div_uni.m7a_port import weekly_claim

    return weekly_claim


def test_battle_step_stops_when_screen_changed():
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    i = src.index("def _battle_step(")
    j = src.index("def _battle_engage_by_z(")
    body = src[i:j]
    assert "if k is None:" in body
    assert "detect_state()" in body
    assert "停止开怪交回主循环处理" in body
    assert body.index("if k is None:") > body.index("if _in_bt:")


def test_is_cap_prompt_text():
    W = _WC()
    rows = [("提示", 0.24, 0.35), ("背包内助燃券持有数量已达上限。", 0.50, 0.51),
            ("清理", 0.39, 0.64), ("前往使用", 0.60, 0.64)]
    assert W.is_cap_prompt(rows) is True
    assert W.is_cap_prompt([("获得物品", 0.50, 0.10), ("点击空白处关闭", 0.50, 0.75)]) is False
    assert W.is_cap_prompt([("积分奖励", 0.08, 0.30)]) is False


class _CapUI:
    """积分奖励页只剩满溢档：点一键领取 → 弹「提示 数量已达上限」→ 点 X 回面板。"""

    def __init__(self):
        self.stage = "home"
        self.clicks = []

    def __call__(self, xy):
        W = _WC()
        self.clicks.append(xy)
        if xy == W.WEEKLY_BADGE_XY:
            self.stage = "panel_partial"
        elif xy == W.CLAIM_BTN_XY:
            self.stage = "cap_prompt"
        elif xy == W.CAP_PROMPT_CLOSE_XY:
            self.stage = "panel_partial"
        elif xy == W.PANEL_CLOSE_XY:
            self.stage = "home"

    def is_reward_panel(self, rows=None):
        return self.stage == "panel_partial"

    def has_claim_button(self, rows=None):
        return self.stage == "panel_partial"

    def is_claim_popup(self, rows=None):
        return False

    def kind_now(self):
        return "du_home" if self.stage == "home" else "reward_panel"


def test_claim_cap_prompt_flow(monkeypatch):
    W = _WC()
    ui = _CapUI()
    monkeypatch.setattr(W, "_click_norm", ui, raising=False)
    monkeypatch.setattr(W, "_kind", ui.kind_now, raising=False)
    monkeypatch.setattr(W, "is_reward_panel", ui.is_reward_panel, raising=False)
    monkeypatch.setattr(W, "has_claim_button", ui.has_claim_button, raising=False)
    monkeypatch.setattr(W, "is_claim_popup", ui.is_claim_popup, raising=False)
    monkeypatch.setattr(W, "is_cap_prompt", lambda *a, **k: ui.stage == "cap_prompt", raising=False)
    monkeypatch.setattr(W, "_wait_for", lambda pred, timeout=6.0, interval=0.6: bool(pred()), raising=False)
    monkeypatch.setattr(W, "required_tiers_claimed", lambda *a, **k: ui.stage == "panel_partial", raising=False)

    class _WS:
        @staticmethod
        def is_weekly_capped(rows=None):
            return True

        @staticmethod
        def describe(rows=None):
            return "本周积分=18000/18000（已满）"

    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_score", _WS, raising=False)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True, detail
    assert ui.clicks == [W.WEEKLY_BADGE_XY, W.CLAIM_BTN_XY, W.CAP_PROMPT_CLOSE_XY, W.PANEL_CLOSE_XY]
    assert "已达上限" in detail or "已领" in detail
