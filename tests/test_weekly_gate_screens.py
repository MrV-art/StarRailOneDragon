# -*- coding: utf-8 -*-
"""周门 v2 的两套分类器 & 领奖入口（2026-12-24，素材回归）。

背景（2026-12-24 实机）：
  · 「指南 → 旷宇纷争 → 差分宇宙」详情页左下显示「周期积分 18000/18000」，点它同样开「积分奖励」面板；
  · 但 `runner._screen_kind()` 曾把它误判成 `du_home` —— 因为 du_home 判据里有
    `"乐园漫记" in 文本`，而「乐园漫记」在指南的旷宇纷争页里也是卡片名（(0.818,0.374)）；
    同一张图 `ui_flow.classify()` 却正确返回 `du_tab`。
  · 后果：`du_home` 名下动作都是照大厅坐标写死的（徽章 (0.095,0.924)/继续进度/开始游戏），
    在详情页上会全点空 → `claim_weekly_rewards()` 等 6 s 后 `BLOCKED_WEEKLY_NO_PANEL`。
修（本轮）：`_screen_kind` 的 du_home 判据收紧——① 文本含「星际和平指南」⇒ 指南页不算大厅；
  ② 「乐园漫记」必须落在左上标题区（rx≤0.30, ry≤0.25）。（详情页于是归 `guide`。）
素材（1920×1080，真机）：
  · 20261224_du_detail_weekly_score.png      指南→差分宇宙详情页（周期积分 18000/18000）
  · 20261224_du_home_weekly_score.png        差分宇宙大厅（左下角 18000/18000）
  · 20261224_weekly_reward_panel_from_detail.png  详情页点 18000 打开的「积分奖励」页
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

DATA = _ROOT / "tests" / "data"
DETAIL = "20261224_du_detail_weekly_score.png"
LOBBY = "20261224_du_home_weekly_score.png"
PANEL = "20261224_weekly_reward_panel_from_detail.png"


def _img(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, "缺素材 %s" % name
    return img


def test_detail_screen_is_guide_not_du_home():
    """指南→差分宇宙详情页：不能判 du_home（乐园漫记 只是指南页卡片名）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    assert R._screen_kind(bgr=_img(DETAIL)) == "guide"


def test_lobby_is_du_home():
    from sr_od.app.div_uni.m7a_port import runner as R

    assert R._screen_kind(bgr=_img(LOBBY)) == "du_home"


def test_reward_panel_from_detail():
    from sr_od.app.div_uni.m7a_port import runner as R

    assert R._screen_kind(bgr=_img(PANEL)) == "reward_panel"


def test_weekly_score_readable_on_both_screens():
    """详情页、大厅：read_weekly_score 都读得到 (18000, 18000)（ROI 同一块 0–0.32 × 0.82–0.95）。"""
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    for name in (DETAIL, LOBBY):
        rows = R._ocr_frame_norm(_img(name))
        assert WS.read_weekly_score(rows) == (18000, 18000), name
        assert WS.is_weekly_capped(rows) is True, name


def test_claim_badge_xy_auto_by_screen(monkeypatch):
    """领奖点击点按屏自动选：大厅→WEEKLY_BADGE_XY；详情页→DETAIL_SCORE_XY（复用的同一条闭环）。"""
    from sr_od.app.div_uni.m7a_port import weekly_claim as WC
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    clicks = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "_wait_for", lambda pred, timeout=6.0, interval=0.6: True)
    monkeypatch.setattr(WC, "has_claim_button", lambda *a, **k: False)   # 已领过 ⇒ 直接关面板
    monkeypatch.setattr(WC, "_click_norm", lambda xy: clicks.append(xy))
    for kind, expect in (("du_home", WC.WEEKLY_BADGE_XY), ("guide", WC.DETAIL_SCORE_XY)):
        clicks.clear()
        monkeypatch.setattr(WC, "_kind", lambda k=kind: k)
        ok, detail = WC.claim_weekly_rewards()
        assert ok is True, detail
        assert clicks[0] == expect, "%s 的首点应是 %r，实际 %r" % (kind, expect, clicks[0])
        assert clicks[-1] == WC.PANEL_CLOSE_XY


def test_claim_refuses_other_screens(monkeypatch):
    from sr_od.app.div_uni.m7a_port import weekly_claim as WC

    monkeypatch.setattr(WC, "_kind", lambda: "reward_panel")
    ok, detail = WC.claim_weekly_rewards()
    assert ok is False and "不领奖" in detail
