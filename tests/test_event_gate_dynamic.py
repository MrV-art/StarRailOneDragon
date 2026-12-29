# -*- coding: utf-8 -*-
"""⑤「看不到阶段行」也要分发单步（G4-1，2026-12-16 作者裁定 A）。

旧：`_our_loop` 的 ①.7 事件页 gate 在阶段行缺失时直接 `_handle_event_ui()` 抢跑；
    ⑤ `if key is None: continue` ⇒ 无阶段行的界面（选择页/站点/面具/事件/面板）
    永远到不了 `flow_step_once` 的 kind 分支 ⇒ 单步与连续跑不是同一套。
新：删 ①.7；⑤ key None 时也调 `flow_step_once()`（flow 自己 fail-closed：
    `界面=unknown ⇒ 不动作`），然后照旧 sleep 2 秒继续。

动态回归：阶段行恒空 + `flow_step_once` 打桩 → 连续循环里它被调用 ≥2 次，
且 `_our_loop` 返回 bool（不是 None）。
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

    def check_title(self, only_legacy: bool = False):
        return False

    def check_auto_battle(self):
        return False

    def check_click_return(self):
        return False


def _run_loop(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"n": 0}

    def _flow_step_once(*a, **k):
        calls["n"] += 1
        return "flow#x 12:00:00 界面=unknown ⇒ **不动作**（fail-closed）"

    monkeypatch.setattr(R, "_dismiss_panel_verified", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_event_close_pos", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "", raising=False)
    # 2026-12-21 优化 #1：`_our_loop` 步前改读自己帧的阶段行（裁剪 OCR）；测试里同样钉空
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "flow_step_once", _flow_step_once, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "screen", type("S", (), {
        "current_screen": staticmethod(lambda *a, **k: "unknown"),
        "is_in_run": staticmethod(lambda *a, **k: False),
    })(), raising=False)

    # 假时钟：每次看表推进 1 秒（真时钟 + time.sleep(2.0) 会让这个测试跑几十秒）
    tick = {"t": 1000.0}

    def _fake_mono():
        tick["t"] += 1.0
        return tick["t"]

    monkeypatch.setattr(time, "monotonic", _fake_mono)
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    ok = R._our_loop(_DummyDu(), max_minutes=1.0)   # 预算 60 秒（假时钟 ~多圈）
    return ok, calls["n"]


def test_flow_dispatched_when_no_stage(monkeypatch):
    """阶段行缺失时，`flow_step_once` 必须被调用（≥2 次）且主循环继续。"""
    ok, n = _run_loop(monkeypatch)
    assert n >= 2, (
        f"阶段行缺失时 flow_step_once 只被调用 {n} 次 —— ⑤ 是不是又回到「key None 就 continue」？"
    )
    assert isinstance(ok, bool), f"_our_loop 应返回 bool，实际 {ok!r}（裸 return 会给 None）"
    assert ok is False, "预算耗尽应返回 False"


def test_event_gate_removed_source_guard():
    """静态兜底：①.7 事件 gate 已删；⑤ 里 key None 分支必须调 flow_step_once。"""
    lines = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8").splitlines()
    assert not any(l.strip() == "_handle_event_ui()" for l in lines), \
        "①.7 事件页 gate 还在（应已删，交给 flow 的 event_panel 分支）"
    i0 = next(k for k, l in enumerate(lines) if l.startswith("def _our_loop("))
    i = next(k for k in range(i0, len(lines)) if lines[k].strip() == "if key is None:")
    # ★ 2026-12-29：原来按「30 行窗口」找 —— 分支里多两行代码（如计时探针）就把靠后的注释挤出窗口 ⇒
    #   误报"没调 flow_step_once"。改成「从 if key is None: 到本分支的 continue」整段（同时去掉注释行）。
    end = next(k for k in range(i, len(lines)) if lines[k].strip() == "continue")
    tail = "\n".join(l for l in lines[i:end + 1] if not l.lstrip().startswith("#"))
    assert "flow_step_once(" in tail, "⑤ 的 key None 分支必须调 flow_step_once(...)"
