# -*- coding: utf-8 -*-
"""本周积分奖励**闭环领取**（作者 2026-12-14）。

真机链路（素材在 `tests/data/`）：
    大厅(积分已满) → 点左下角标志 → 积分奖励页(一键领取) → 点它
    → 获得物品弹窗 → 点空白 → 回积分奖励页(按钮消失) → 点 X → 回大厅

测试策略：
    * 判据函数（is_reward_panel / has_claim_button / is_claim_popup）用 **真机帧 OCR 文本**验证；
    * 闭环用**桩**模拟点击后的界面序列，验证每一步的后置条件与 BLOCKED 具名终态；
    * 不需要真机、不点任何按钮。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
DATA = _HERE / "data"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _WC():
    from sr_od.app.div_uni.m7a_port import weekly_claim

    return weekly_claim


# ─────────────── 判据：用真机帧的 OCR 文本 ───────────────

#: `du_weekly_reward_panel.png` 实测 OCR（未领）
PANEL_UNCLAIMED = [("积分奖励", 0.08, 0.30), ("8/12", 0.66, 0.31), ("规则说明", 0.85, 0.31),
                   ("一键领取", 0.861, 0.672), ("当前积分", 0.09, 0.66), ("18000/18000", 0.17, 0.69)]
#: `du_weekly_reward_claimed.png` 实测 OCR（已领，按钮消失）
PANEL_CLAIMED = [("积分奖励", 0.08, 0.30), ("12/12", 0.66, 0.31), ("规则说明", 0.85, 0.31),
                 ("当前积分", 0.09, 0.66), ("18000/18000", 0.17, 0.69)]
#: `du_weekly_claim_items.png` 实测 OCR（获得物品弹窗）
CLAIM_POPUP = [("获得物品", 0.50, 0.16), ("命运的足迹", 0.13, 0.57), ("星琼", 0.23, 0.57),
               ("点击空白处关闭", 0.50, 0.75)]


def test_panel_detected_both_states():
    W = _WC()
    assert W.is_reward_panel(PANEL_UNCLAIMED) is True
    assert W.is_reward_panel(PANEL_CLAIMED) is True


def test_claim_button_presence_is_the_difference():
    """未领有「一键领取」，已领没有 —— 这是"领没领过"的判据。"""
    W = _WC()
    assert W.has_claim_button(PANEL_UNCLAIMED) is True
    assert W.has_claim_button(PANEL_CLAIMED) is False


def test_popup_detected():
    W = _WC()
    assert W.is_claim_popup(CLAIM_POPUP) is True
    assert W.is_claim_popup(PANEL_UNCLAIMED) is False


def test_frames_exist():
    for name in ("du_weekly_home_capped.png", "du_weekly_reward_panel.png",
                 "du_weekly_claim_items.png", "du_weekly_reward_claimed.png"):
        assert (DATA / name).is_file(), "缺素材 %s" % name


# ─────────────── 闭环：桩驱动 ───────────────


class _FakeUI:
    """模拟：点标志→未领面板；点一键领取→弹窗；点空白→已领面板；点 X→大厅。"""

    def __init__(self, *, capped=True, start="du_home", panel_has_button=True):
        self.kind = start
        self.capped = capped
        self.stage = "home"           # home / panel_unclaimed / popup / panel_claimed
        self.panel_has_button = panel_has_button
        self.clicks = []

    def __call__(self, xy):
        self.clicks.append(xy)
        W = _WC()
        if xy == W.WEEKLY_BADGE_XY:
            self.stage = "panel_unclaimed" if self.panel_has_button else "panel_claimed"
        elif xy == W.CLAIM_BTN_XY:
            self.stage = "popup"
        elif xy == W.BLANK_XY:
            self.stage = "panel_claimed"
        elif xy == W.PANEL_CLOSE_XY:
            self.stage = "home"

    # 判据替身
    def is_reward_panel(self, rows=None):
        return self.stage in ("panel_unclaimed", "panel_claimed")

    def has_claim_button(self, rows=None):
        return self.stage == "panel_unclaimed"

    def is_claim_popup(self, rows=None):
        return self.stage == "popup"

    def kind_now(self):
        # stage=="home" 时返回构造时给的界面（方便模拟"不在大厅"）
        return self.kind if self.stage == "home" else "reward_panel"


def _wire(monkeypatch, ui, capped=True):
    W = _WC()
    monkeypatch.setattr(W, "_click_norm", ui, raising=False)
    monkeypatch.setattr(W, "_kind", ui.kind_now, raising=False)
    monkeypatch.setattr(W, "is_reward_panel", ui.is_reward_panel, raising=False)
    monkeypatch.setattr(W, "has_claim_button", ui.has_claim_button, raising=False)
    monkeypatch.setattr(W, "is_claim_popup", ui.is_claim_popup, raising=False)
    monkeypatch.setattr(W, "_wait_for", lambda pred, timeout=6.0, interval=0.6: bool(pred()),
                        raising=False)

    class _WS:
        @staticmethod
        def is_weekly_capped(rows=None):
            return capped

        @staticmethod
        def describe(rows=None):
            return "本周积分=18000/18000（已满）"

    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_score", _WS, raising=False)
    return W


def test_claim_full_flow(monkeypatch):
    ui = _FakeUI()
    W = _wire(monkeypatch, ui)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True, detail
    assert ui.clicks == [W.WEEKLY_BADGE_XY, W.CLAIM_BTN_XY, W.BLANK_XY, W.PANEL_CLOSE_XY]
    assert "已领取" in detail or "一键领取" in detail


def test_claim_skips_when_not_capped(monkeypatch):
    ui = _FakeUI()
    W = _wire(monkeypatch, ui, capped=False)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True and "未满" in detail
    assert ui.clicks == [], "未满时不许点任何东西"


def test_claim_when_already_claimed_only_closes(monkeypatch):
    """已领过（面板无「一键领取」）⇒ 只关面板，不点领取。"""
    ui = _FakeUI(panel_has_button=False)
    W = _wire(monkeypatch, ui)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True, detail
    assert ui.clicks == [W.WEEKLY_BADGE_XY, W.PANEL_CLOSE_XY]


def test_claim_blocked_when_not_home(monkeypatch):
    ui = _FakeUI(start="in_run")
    W = _wire(monkeypatch, ui)
    ok, detail = W.claim_weekly_rewards()
    assert ok is False and "不在大厅" in detail


def test_claim_blocked_when_panel_never_opens(monkeypatch):
    W = _WC()

    class _Stuck(_FakeUI):
        def __call__(self, xy):
            self.clicks.append(xy)      # 点了没反应

    ui = _Stuck()
    monkeypatch.setattr(W, "_click_norm", ui, raising=False)
    monkeypatch.setattr(W, "_kind", lambda: "du_home", raising=False)
    monkeypatch.setattr(W, "is_reward_panel", lambda rows=None: False, raising=False)
    monkeypatch.setattr(W, "_wait_for", lambda pred, timeout=6.0, interval=0.6: False,
                        raising=False)

    class _WS:
        @staticmethod
        def is_weekly_capped(rows=None):
            return True

        @staticmethod
        def describe(rows=None):
            return "已满"

    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_score", _WS, raising=False)
    ok, detail = W.claim_weekly_rewards()
    assert ok is False and detail == W.BLOCKED_NO_PANEL


def test_dry_run_never_clicks(monkeypatch):
    ui = _FakeUI()
    W = _wire(monkeypatch, ui)
    ok, detail = W.claim_weekly_rewards(dry=True)
    assert ok is True and "[dry]" in detail
    assert ui.clicks == []

def test_wait_for_invalidates_obs_each_poll(monkeypatch):
    """★ 2026-12-16 B 根因：轮询必须每轮作废 P1 快照（否则 detect_state 一直读同一帧 ⇒ 永远 False）。"""
    W = _WC()
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"inv": 0, "pred": 0}

    def fake_inv():
        calls["inv"] += 1

    def pred():
        calls["pred"] += 1
        return calls["pred"] >= 2

    monkeypatch.setattr(R, "_obs_invalidate", fake_inv)
    ok = W._wait_for(pred, timeout=5.0, interval=0.01)
    assert ok is True
    assert calls["inv"] >= 2, "每轮都要 _obs_invalidate（否则快照一直是第一帧）：%s" % (calls,)
    assert calls["pred"] == calls["inv"], "每次 pred 之前必须作废一次：%s" % (calls,)


def test_wait_for_source_invalidates_snapshot():
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/weekly_claim.py").read_text(encoding="utf-8")
    i = src.index("def _wait_for(")
    body = src[i:i + 1700]
    assert "_obs_invalidate()" in body



# ─────────────── 2026-12-17：沉浸器达上限 ⇒ 部分领取（**星琼 + 18000 已领**即可） ───────────────


def test_unclaimed_tiers_on_real_frames():
    """真机帧：未领 = 10 张全带红 `!`；已领 = 0 张。"""
    import cv2
    import numpy as np

    W = _WC()
    un = cv2.imdecode(np.fromfile(str(DATA / "du_weekly_reward_panel.png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    cl = cv2.imdecode(np.fromfile(str(DATA / "du_weekly_reward_claimed.png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert W.unclaimed_tier_indexes(un) == list(range(10))
    assert W.unclaimed_tier_indexes(cl) == []
    assert W.required_tiers_claimed(un) is False
    assert W.required_tiers_claimed(cl) is True


def _paint_red_tiers(img, idxs):
    import cv2
    import numpy as np

    W = _WC()
    out = img.copy()
    h, w = out.shape[:2]
    for idx in idxs:
        cx = W.TIER_CX0 + idx * W.TIER_CX_STEP
        out[int(0.42 * h):int(0.47 * h), int((cx - 0.01) * w):int((cx + 0.02) * w)] = (0, 0, 255)
    return out


def test_required_tiers_ignore_immersifier_tier():
    """部分领取帧：1800（沉浸器）红 `!` 不算失败；星琼档 / 18000 红 `!` 才算失败。"""
    import cv2
    import numpy as np

    W = _WC()
    cl = cv2.imdecode(np.fromfile(str(DATA / "du_weekly_reward_claimed.png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    img = _paint_red_tiers(cl, [0])
    assert W.unclaimed_tier_indexes(img) == [0]
    assert W.required_tiers_claimed(img) is True, "只有沉浸器（1800）溢出 ⇒ 应判成功"
    img2 = _paint_red_tiers(cl, list(W.REQUIRED_TIER_INDEXES))
    assert W.required_tiers_claimed(img2) is False, "星琼/18000 没领 ⇒ 必须判失败"


class _PartialUI(_FakeUI):
    """部分领取：一键领取→弹窗→点空白→**按钮仍在**（溢出档被跳过，星琼+18000 已领）。"""

    def __init__(self, popup=True):
        super().__init__()
        self.popup = popup

    def __call__(self, xy):
        self.clicks.append(xy)
        W = _WC()
        if xy == W.WEEKLY_BADGE_XY:
            self.stage = "panel_partial"
        elif xy == W.CLAIM_BTN_XY:
            self.stage = "popup" if self.popup else "panel_partial"
        elif xy == W.BLANK_XY:
            self.stage = "panel_partial"
        elif xy == W.PANEL_CLOSE_XY:
            self.stage = "home"

    def is_reward_panel(self, rows=None):
        return self.stage == "panel_partial"

    def has_claim_button(self, rows=None):
        return self.stage == "panel_partial"

    def is_claim_popup(self, rows=None):
        return self.stage == "popup"


def test_claim_partial_when_immersifier_capped(monkeypatch):
    """沉浸器满 ⇒ 一键领取只领其余档（按钮仍在）⇒ 必须判成功，不报 BLOCKED_WEEKLY_NO_CLAIM_BTN。"""
    ui = _PartialUI()
    W = _wire(monkeypatch, ui)
    monkeypatch.setattr(W, "required_tiers_claimed",
                        lambda *a, **k: ui.stage == "panel_partial", raising=False)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True, detail
    assert "星琼" in detail
    assert ui.clicks == [W.WEEKLY_BADGE_XY, W.CLAIM_BTN_XY, W.BLANK_XY, W.PANEL_CLOSE_XY]


def test_claim_no_popup_when_only_overflow_left(monkeypatch):
    """只剩溢出的沉浸器时点了「一键领取」不弹窗 ⇒ 星琼+18000 已领要判成功（不报 BLOCKED_POPUP）。"""
    ui = _PartialUI(popup=False)
    W = _wire(monkeypatch, ui)
    monkeypatch.setattr(W, "required_tiers_claimed",
                        lambda *a, **k: ui.stage == "panel_partial", raising=False)
    ok, detail = W.claim_weekly_rewards()
    assert ok is True, detail
    assert "星琼" in detail
    assert ui.clicks == [W.WEEKLY_BADGE_XY, W.CLAIM_BTN_XY, W.PANEL_CLOSE_XY]


def test_required_tiers_include_gray_ticket():
    """用户 2026-12-17 追加：**灰色的那个通票**（星轨通票）在 7200 档（卡序 3）也要算必领。"""
    W = _WC()
    assert 3 in W.REQUIRED_TIER_INDEXES
    import cv2
    import numpy as np
    cl = cv2.imdecode(np.fromfile(str(DATA / "du_weekly_reward_claimed.png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert cl is not None
    img = _paint_red_tiers(cl, [3])
    assert W.unclaimed_tier_indexes(img) == [3]
    assert W.required_tiers_claimed(img) is False, "灰票(7200)没领 ⇒ 必须判失败"
