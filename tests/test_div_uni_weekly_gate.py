# -*- coding: utf-8 -*-
"""差分宇宙 · 一条龙「每周跑到目标积分」门（2026-12-23 作者；裁决 A）。

作者原话：「可以把差分宇宙在一条龙里打开呢，然后他的设置里可以设置每周跑到 18000 就行，
这样就类似绝区零的那种每周跑一次」。

实现：
- `DivUniConfig.weekly_score_target`（默认 18000；0 = 不检查）
- `DivUniApp._run_weekly`：**只在差分宇宙大厅**（`_screen_kind() == "du_home"`，左下角显示
  `本周积分 18000/18000`）才读本周积分（2026-12-23 实机证：`ensure_ready(enter_run=False)` 停的
  难度 V 详情页不是大厅、读不到）——
    · 已达目标 ⇒ 顺手领每周奖励（满则领），不再开新局；
    · 没到     ⇒ 进局跑一局；结算回大厅后再读，仍没到 ⇒ 再开一局；
    · 不在大厅（一条龙刚启动时在大世界/详情页）⇒ 读不到 ⇒ fail-open：照老行为进局跑一局
      （首次最多多打一局）；跑完回到大厅再读分决定是否继续。
  fail-open：在 du_home 但读到 (0,0)（OCR 失败）⇒ 第一局前照老行为跑一局；跑过一局还读不到就不再开新局。
- 纯函数：`_weekly_reached` / `_read_weekly_from_screen` / `WEEKLY_MAX_GAMES`。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _rows(cur, total):
    return [(f"{cur} / {total}", 0.12, 0.88)]


class FakeRunner:
    """最小 runner 替身：`_screen_kind` / `ensure_ready(enter_run=…)` / `_our_loop` / `_ocr_frame_norm`。"""

    def __init__(self, seq, loop_ok=True, kind="du_home"):
        self.seq = list(seq)
        self.kind = kind
        self.calls = []
        self.loop_calls = 0
        self.reads = 0
        self.loop_ok = loop_ok

    def _screen_kind(self):
        return self.kind

    def _frame_grab(self):
        return "frame"

    def _ocr_frame_norm(self, bgr=None):
        assert self.kind == "du_home", "不在大厅屏时不该读本周积分"
        self.reads += 1
        v = self.seq.pop(0) if self.seq else (0, 0)
        return _rows(*v)

    def ensure_ready(self, ctl, *, enter_run=True, retries=2):
        self.calls.append(("ensure_ready", bool(enter_run)))
        return True

    def _our_loop(self, du, max_minutes=1.0, **kw):
        self.loop_calls += 1
        self.calls.append(("loop",))
        if self.loop_ok:
            self.kind = "du_home"        # 一局打完回到主界面/大厅
        return self.loop_ok


def _gw():
    from sr_od.application.div_uni import div_uni_app as A
    from sr_od.app.div_uni.m7a_port import weekly_claim as WC
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    return A, WC, WS


def test_weekly_reached_rules():
    A, _WC, _WS = _gw()
    assert A._weekly_reached(18000, 18000, 18000) is True
    assert A._weekly_reached(17999, 18000, 18000) is False
    assert A._weekly_reached(18000, 18000, 0) is False, "target=0 ⇒ 不检查"
    assert A._weekly_reached(0, 0, 18000) is False, "读不到 ⇒ 不算达标（fail-open）"
    assert A.WEEKLY_MAX_GAMES >= 1


def test_read_weekly_from_screen():
    A, _WC, _WS = _gw()
    r = FakeRunner([(18000, 18000)])
    assert A._read_weekly_from_screen(r) == (18000, 18000)

    class Boom(FakeRunner):
        def _ocr_frame_norm(self, bgr=None):
            raise RuntimeError("ocr fail")

    assert A._read_weekly_from_screen(Boom([])) == (0, 0)


def test_weekly_target_config_property(monkeypatch):
    from sr_od.application.div_uni.div_uni_config import DivUniConfig

    cfg = object.__new__(DivUniConfig)       # 不触发 YamlConfig 文件读写
    store = {}
    monkeypatch.setattr(DivUniConfig, "get", lambda self, k, d=None: store.get(k, d), raising=False)
    monkeypatch.setattr(DivUniConfig, "update", lambda self, k, v: store.__setitem__(k, v), raising=False)
    assert cfg.weekly_score_target == 18000, "默认 18000"
    cfg.weekly_score_target = 12000
    assert store["weekly_score_target"] == 12000 and cfg.weekly_score_target == 12000
    cfg.weekly_score_target = 0
    assert cfg.weekly_score_target == 0, "0 = 不检查"
    cfg.weekly_score_target = -3
    assert cfg.weekly_score_target == 0
    store["weekly_score_target"] = "abc"
    assert cfg.weekly_score_target == 18000, "坏值回默认"


def test_run_weekly_skips_when_already_reached(monkeypatch):
    """已在大厅且本周积分已达目标 ⇒ 不导航、不开局，满则领奖。"""
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: claimed.append(1) or (True, "stub"))
    r = FakeRunner([(18000, 18000)], kind="du_home")
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 0, "已达目标 ⇒ 不开新局"
    assert r.calls == [], "在大厅读分即可：不必 ensure_ready 导航"
    assert r.reads == 1
    assert claimed == [1], "积分满了顺手领每周奖励"


def test_run_weekly_from_world_runs_then_rechecks(monkeypatch):
    """不在大厅（大世界/详情页）⇒ 读不到 ⇒ fail-open 先跑一局；回大厅后读分决定再开/停。"""
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: claimed.append(1) or (True, "stub"))
    r = FakeRunner([(12000, 18000), (18000, 18000)], kind="world_entrance")
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.calls == [("ensure_ready", True), ("loop",),
                       ("ensure_ready", True), ("loop",)], r.calls
    assert r.loop_calls == 2, "第一局前不在大厅读不到 → 跑一局；大厅读到 12000 没到 → 再跑一局；读到 18000 ⇒ 停"
    assert r.reads == 2, "只在 du_home 读分"


def test_run_weekly_unreadable_at_du_home_single_run(monkeypatch):
    """在 du_home 但 OCR 读不到 (0,0) ⇒ 不循环：照老行为只跑一局。"""
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    r = FakeRunner([(0, 0), (0, 0), (0, 0)], kind="du_home")
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 1, "读不到积分 ⇒ 只跑一局，不连开多局"
    assert r.calls == [("ensure_ready", True), ("loop",)], r.calls


def test_run_weekly_stops_on_failed_game(monkeypatch):
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    r = FakeRunner([(12000, 18000), (12000, 18000)], kind="du_home", loop_ok=False)
    assert A.DivUniApp._run_weekly(None, object(), r, object(), 18000) is False
    assert r.loop_calls == 1
