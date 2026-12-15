# -*- coding: utf-8 -*-
"""事件页 gate 的**动态**回归（2026-12-15 待办 4）。

背景（失效分析 `docs/FMEA-主循环裸return.md`）：
  `_our_loop` 的「①.7 事件页」分支结尾曾经是裸 `return`（来自 `d3856717` 的批量替换），
  一处理完事件页主循环就返回 None ⇒ 连续跑 11 分钟后静默结束。
  当时的回归只有静态断言（`tests/test_loop_bare_return.py`：代码里写的是 `continue`）。
  这里补一个**动态**回归：真的让 `_our_loop` 在「事件页 + 阶段行缺失」下跑，
  断言事件页被处理 **≥2 次**（第一次处理完还会继续循环，而不是退出）。

做法：把主循环需要的判据全部打桩（阶段行空、是事件页、面板关闭函数 → 假），
再用**假时钟**让 `max_minutes` 预算在几次循环后耗尽（真时钟 + sleep 太慢）。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


class _DummyDu:
    """冒充 DivergentUniverse：主循环只用到这几个属性和面板检查方法。"""

    end_loop = False
    result = False

    def check_title(self):
        return False

    def check_auto_battle(self):
        return False

    def check_click_return(self):
        return False


def _run_loop(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"n": 0}

    def _handle_event_ui(max_pages: int = 12):
        calls["n"] += 1
        return True

    monkeypatch.setattr(R, "_dismiss_panel_verified", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_event_close_pos", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_is_event_page", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(R, "_handle_event_ui", _handle_event_ui, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)

    # 假时钟：每次看表推进 1 秒（真时钟 + time.sleep(1.0) 会让这个测试跑几十秒）
    tick = {"t": 1000.0}

    def _fake_mono():
        tick["t"] += 1.0
        return tick["t"]

    monkeypatch.setattr(time, "monotonic", _fake_mono)
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    ok = R._our_loop(_DummyDu(), max_minutes=0.1)   # 预算 6 秒（假时钟 ~6 圈）
    return ok, calls["n"]


def test_event_gate_continues_loop(monkeypatch):
    """事件页处理完必须**继续循环**：处理 ≥2 次、返回值是 bool（不是 None）。"""
    ok, n = _run_loop(monkeypatch)
    assert n >= 2, (
        f"事件页只被处理 {n} 次 —— 主循环处理完就退出了（是不是又变回裸 return？）"
    )
    assert isinstance(ok, bool), f"_our_loop 应返回 bool，实际 {ok!r}（裸 return 会给 None）"
    assert ok is False, "预算耗尽应返回 False"


def test_event_gate_keeps_loop_alive_source_guard():
    """静态兜底：事件页分支必须 continue（与 test_loop_bare_return.py 同一判据）。"""
    lines = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lines) if l.strip() == "_handle_event_ui()")
    tail = "\n".join(lines[i:i + 4])
    assert "continue" in tail
