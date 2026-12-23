# -*- coding: utf-8 -*-
"""`_our_loop(max_runs=…)` ——「一局就停」（作者 2026-12-22）。

现象：run56 20:38 通关 13/13 → 20:40 结算点「返回主界面」→ 20:41 大厅点「开始游戏」→ 20:43 新局 1/13，
      作者没有下指令却在自动开下一局（`run_continuous.py --minutes 100` 的语义 = 预算内一直连跑）。
修：`_our_loop` 加 `max_runs`（0=不限，应用/旧入口默认不变）；看到结算页 settle_report ⇒ 本局结束，
    回大厅（world=LOBBY）计 1 局，打满即结束（不点「开始游戏」）。
    `tools/dbg/run_continuous.py --max-runs` 默认 1（一局就停；`--max-runs 0` = 旧行为）。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


class _DummyDu:
    end_loop = False
    result = False

    def check_title(self, only_legacy: bool = False):
        return False

    def check_auto_battle(self):
        return False

    def check_click_return(self):
        return False


def _run_loop(monkeypatch, max_runs):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"n": 0}

    def _flow_step_once(*a, **k):
        calls["n"] += 1
        # 第 1 步：结算页（settle_report）出现；之后都是大厅里的普通步骤
        if calls["n"] == 1:
            return "flow#104 20:40:39 界面=settle_report ⇒ 点「返回主界面」（结果=True）"
        return "flow#x 12:00:00 界面=du_home ⇒ 点「开始游戏」"

    monkeypatch.setattr(R, "_dismiss_panel_verified", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_event_close_pos", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "flow_step_once", _flow_step_once, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)

    # 屏幕：结算完回大厅（current_screen='divergent_main'、不在局内）
    from sr_od.app.div_uni.m7a_compat import screen as _sm
    monkeypatch.setattr(_sm, "current_screen", lambda *a, **k: "divergent_main", raising=False)
    monkeypatch.setattr(_sm, "is_in_run", lambda *a, **k: False, raising=False)

    tick = {"t": 1000.0}

    def _fake_mono():
        tick["t"] += 1.0
        return tick["t"]

    monkeypatch.setattr(time, "monotonic", _fake_mono)
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    ok = R._our_loop(_DummyDu(), max_minutes=1.0, max_runs=max_runs)
    return ok, calls["n"]


def test_max_runs_one_stops_at_lobby_after_settle(monkeypatch):
    """max_runs=1：看到结算页、回大厅后主循环结束（返回 True，不再开下一局）。"""
    ok, n = _run_loop(monkeypatch, max_runs=1)
    assert ok is True, f"一局结算完应正常结束（True），实际 {ok!r}"
    assert n == 1, f"结算后不该再调 flow_step_once（会去点「开始游戏」），实际调了 {n} 次"


def test_max_runs_zero_keeps_running_until_budget(monkeypatch):
    """max_runs=0（不限）：结算回大厅后继续跑，直到时间预算耗尽 → False。"""
    ok, n = _run_loop(monkeypatch, max_runs=0)
    assert ok is False, "max_runs=0 时预算耗尽应返回 False"
    assert n >= 3, f"max_runs=0 应继续在大厅/新局之间跑，flow_step_once 只调了 {n} 次"


def test_run_continuous_defaults_to_one_run():
    """源码守卫：run_continuous.py 的 --max-runs 默认 1（一局就停），并真的传给 _our_loop。"""
    src = (ROOT / "tools" / "dbg" / "run_continuous.py").read_text(encoding="utf-8")
    assert '"--max-runs"' in src, "缺 --max-runs 选项"
    assert "default=1" in src, "--max-runs 默认必须是 1（一局就停）"
    assert "max_runs=args.max_runs" in src, "必须把 --max-runs 传给 _our_loop"


def test_our_loop_has_max_runs_param():
    import inspect
    from sr_od.app.div_uni.m7a_port import runner as R

    sig = inspect.signature(R._our_loop)
    assert "max_runs" in sig.parameters, "_our_loop 必须有 max_runs 参数"
    assert sig.parameters["max_runs"].default == 0, "默认 0（不限）→ 应用/旧入口行为不变"
