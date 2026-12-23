# -*- coding: utf-8 -*-
"""差分宇宙 · 一条龙「每周跑到目标积分」门（2026-12-23 作者）。

作者原话：「可以把差分宇宙在一条龙里打开呢，然后他的设置里可以设置每周跑到 18000 就行，
这样就类似绝区零的那种每周跑一次」。

实现：
- `DivUniConfig.weekly_score_target`（默认 18000；0 = 不检查）
- `DivUniApp._run_weekly`：到差分宇宙大厅读本周积分（左下角 `18000/18000`）——
  已达标 ⇒ 跳过（满则顺手领每周奖励）；没到 ⇒ 进局跑一局；结算回大厅后再读，仍没到 ⇒ 再开一局。
  fail-open：读不到积分 ⇒ 不按目标循环（照老行为只跑一局），绝不因为读不到就连开多局。
- 纯函数：`_weekly_reached` / `_read_weekly_from_screen` / `WEEKLY_MAX_GAMES`。
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _rows(cur, total):
    return [(f"{cur} / {total}", 0.12, 0.88)]


class FakeRunner:
    """最小 runner 替身：`ensure_ready(enter_run=…)` / `_our_loop` / `_ocr_frame_norm`。"""

    def __init__(self, seq, loop_ok=True):
        self.seq = list(seq)
        self.calls = []
        self.loop_calls = 0
        self.loop_ok = loop_ok

    def _frame_grab(self):
        return "frame"

    def _ocr_frame_norm(self, bgr=None):
        v = self.seq.pop(0) if self.seq else (0, 0)
        return _rows(*v)

    def ensure_ready(self, ctl, *, enter_run=True, retries=2):
        self.calls.append(("ensure_ready", bool(enter_run)))
        return True

    def _our_loop(self, du, max_minutes=1.0, **kw):
        self.loop_calls += 1
        self.calls.append(("loop",))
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
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: claimed.append(1) or (True, "stub"))
    r = FakeRunner([(18000, 18000)])
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 0, "已达目标 ⇒ 不开新局"
    assert r.calls == [("ensure_ready", False)], "只到大厅读积分，不点继续进度"
    assert claimed == [1], "积分满了顺手领每周奖励"


def test_run_weekly_runs_until_reached(monkeypatch):
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    r = FakeRunner([(12000, 18000), (18000, 18000)])
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 1, "没到 ⇒ 跑一局；回来读到 18000 ⇒ 停"
    assert r.calls == [("ensure_ready", False), ("ensure_ready", True), ("loop",),
                       ("ensure_ready", False)]


def test_run_weekly_unreadable_fail_open_single_run(monkeypatch):
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    r = FakeRunner([(0, 0), (0, 0), (0, 0)], loop_ok=True)
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 1, "读不到积分 ⇒ 照老行为只跑一局，不连开多局"
    assert r.calls == [("ensure_ready", False), ("ensure_ready", True), ("loop",)]


def test_run_weekly_stops_on_failed_game(monkeypatch):
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    r = FakeRunner([(12000, 18000), (12000, 18000)], loop_ok=False)
    assert A.DivUniApp._run_weekly(None, object(), r, object(), 18000) is False
    assert r.loop_calls == 1
