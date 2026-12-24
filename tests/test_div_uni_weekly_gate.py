# -*- coding: utf-8 -*-
"""差分宇宙 · 一条龙「每周跑到目标积分」门（2026-12-23 作者；2026-12-24 v2）。

作者原话：「可以把差分宇宙在一条龙里打开呢，然后他的设置里可以设置每周跑到 18000 就行，
这样就类似绝区零的那种每周跑一次」。

v2（2026-12-24 实机验证）：读分点有两个——
  · 差分宇宙大厅 `du_home`（左下角标志）
  · 指南 → 旷宇纷争 → 差分宇宙 **详情页**（左下「周期积分 18000/18000」；点它同样开「积分奖励」面板）
一条龙从大世界起跑时读不到 ⇒ 自己走「指南→差分宇宙」到详情页读（`_goto_weekly_detail_screen`）：
  · 已达目标 ⇒ **不进局**：满则领奖（`weekly_claim.claim_weekly_rewards()` 按屏自动选点击点）→ 回大世界；
  · 没到     ⇒ 进局跑一局（ensure_ready + _our_loop）；结算回大厅再读，仍没到 ⇒ 再开一局；
  · 读不到（OCR 失败）⇒ fail-open：第一局前照老行为跑一局；跑过一局还读不到就不再开新局。
上限：`WEEKLY_MAX_GAMES` 局 / `FLOW_TIMEOUT_SECONDS` 总时长。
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
    """最小 runner 替身：`_screen_kind` / `ensure_ready(enter_run=…)` / `_our_loop` / `_ocr_frame_norm`。

    不在能读分的屏（main 等）时 `_ocr_frame_norm` 返回空 rows —— 和实机一样读不到 (0,0)。
    """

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
        self.reads += 1
        if self.kind not in ("du_home", "guide"):
            return []
        v = self.seq.pop(0) if self.seq else (0, 0)
        return _rows(*v)

    def ensure_ready(self, ctl, *, enter_run=True, retries=2):
        self.calls.append(("ensure_ready", bool(enter_run)))
        return True

    def _our_loop(self, du, max_minutes=1.0, **kw):
        self.loop_calls += 1
        self.calls.append(("loop",))
        if self.loop_ok:
            self.kind = "du_home"          # 一局打完回到主界面/大厅
        return self.loop_ok


def _gw():
    from sr_od.application.div_uni import div_uni_app as A
    from sr_od.app.div_uni.m7a_port import weekly_claim as WC
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    return A, WC, WS


def _patch_aux(monkeypatch, calls, goto=None):
    """把「去详情页读分」「回大世界」换成记录桩。"""
    A, _WC, _WS = _gw()

    def _goto_stub(runner):
        calls.append("goto")
        if goto is not None:
            goto(runner)
        return True

    def _back_stub(runner):
        calls.append("back")

    monkeypatch.setattr(A, "_goto_weekly_detail_screen", _goto_stub)
    monkeypatch.setattr(A, "_back_to_world", _back_stub)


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


def test_run_weekly_reached_at_home_skips_and_claims(monkeypatch):
    """在大厅且已达目标 ⇒ 不导航、不开局；满则领奖 → 回大世界。"""
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "claim_weekly_rewards",
                        lambda *a, **k: claimed.append(1) or (True, "stub"))
    calls = []
    _patch_aux(monkeypatch, calls)
    r = FakeRunner([(18000, 18000)], kind="du_home")
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 0, "已达目标 ⇒ 不开新局"
    assert r.calls == [], "能读分就不用 ensure_ready 导航"
    assert calls == ["back"], "不走去详情页；领完回大世界"
    assert claimed == [1], "积分满了顺手领每周奖励"


def test_run_weekly_from_world_navigates_to_detail_then_reached(monkeypatch):
    """一条龙从大世界起跑：读不到 ⇒ 走指南到详情页读 ⇒ 18000 达标 ⇒ 不进局、领奖、回大世界。"""
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "claim_weekly_rewards",
                        lambda *a, **k: claimed.append(1) or (True, "stub"))
    calls = []
    r = FakeRunner([], kind="main")

    def _goto(runner):
        runner.kind = "guide"               # 到了详情页（能读分）
        runner.seq = [(18000, 18000)]

    _patch_aux(monkeypatch, calls, goto=_goto)
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 0, "达标 ⇒ 不进局"
    assert r.calls == []
    assert calls == ["goto", "back"]
    assert claimed == [1]
    assert r.reads >= 2, "先在 main 读一次(0,0)，到详情页再读一次(18000)"


def test_run_weekly_from_world_not_reached_runs_game_then_reaches(monkeypatch):
    """详情页读到 12000 < 18000 ⇒ 进局跑一局；回大厅再读 18000 ⇒ 停。"""
    A, WC, WS = _gw()
    claimed = []
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: True)
    monkeypatch.setattr(WC, "claim_weekly_rewards",
                        lambda *a, **k: claimed.append(1) or (True, "stub"))
    calls = []
    r = FakeRunner([], kind="main")

    def _goto(runner):
        runner.kind = "guide"
        runner.seq = [(12000, 18000), (18000, 18000)]

    _patch_aux(monkeypatch, calls, goto=_goto)
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 1, "详情页没到 ⇒ 跑一局；回大厅读 18000 ⇒ 停"
    assert r.calls == [("ensure_ready", True), ("loop",)], r.calls
    assert calls == ["goto", "back"]
    assert claimed == [1]


def test_run_weekly_unreadable_fail_open_single_run(monkeypatch):
    """到哪里都读不到 ⇒ 不循环：照老行为只跑一局。"""
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    calls = []
    _patch_aux(monkeypatch, calls, goto=None)     # goto 不改变 kind ⇒ 仍读不到
    r = FakeRunner([], kind="main")
    ok = A.DivUniApp._run_weekly(None, object(), r, object(), 18000)
    assert ok is True
    assert r.loop_calls == 1, "读不到积分 ⇒ 只跑一局，不连开多局"
    assert r.calls == [("ensure_ready", True), ("loop",)], r.calls
    assert calls == ["goto"], "读不到先去详情页试一次；跑完一局不再回读（_unreadable_here）"


def test_run_weekly_stops_on_failed_game(monkeypatch):
    A, WC, WS = _gw()
    monkeypatch.setattr(WS, "is_weekly_capped", lambda *a, **k: False)
    monkeypatch.setattr(WC, "claim_weekly_rewards", lambda *a, **k: (True, "stub"))
    calls = []
    _patch_aux(monkeypatch, calls)
    r = FakeRunner([(12000, 18000), (12000, 18000)], kind="du_home", loop_ok=False)
    assert A.DivUniApp._run_weekly(None, object(), r, object(), 18000) is False
    assert r.loop_calls == 1
