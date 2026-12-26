# -*- coding: utf-8 -*-
"""「被顶下线 → 回局内」恢复链接回入口 + Agent 入口薄壳（2026-12-15 作者）。

实机 22:58：被顶下线弹窗 ⇒ `_screen_kind()`='kicked'（我们认得出），但
  · `ensure_in_run()`（恢复链，2026-12-01 写的）**没有任何生产调用方**；
  · `run_continuous` 入口走 `entry.navigate_to_mode_select()`，它用 OneDragon 的
    `screen.current_screen()`（对弹窗 = unknown）⇒ 连按 6 次 ESC。
修：
  · `ensure_ready()`：`_screen_kind() in (kicked, login)` ⇒ 先走 `ensure_in_run()`；
  · `entry.navigate_to_mode_select()` 开头同样短路到恢复链；
  · `entry._normalize_to_world()` 见到 kicked ⇒ **不再按 ESC**，交回。
  · 新增 `tools/dbg/agent.py`（status/enter/leave/settle），只调既有唯一实现。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


def _E():
    from sr_od.app.div_uni.m7a_port import entry
    return entry


class _Ctl:
    is_game_window_ready = True


def test_ensure_ready_kicked_goes_through_recovery_chain(monkeypatch):
    R = _R()
    calls = {"rec": 0}
    monkeypatch.setattr(R, "_dismiss_event_panel", lambda *a, **k: None)
    monkeypatch.setattr(R, "_leave_pause_if_any", lambda *a, **k: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "kicked")
    # ★ 2026-12-17：`screen.is_in_run()` 会看实时屏（先于 kicked 判定）⇒ 游戏恰好在局内时本用例假失败；钉死它。
    from sr_od.app.div_uni.m7a_compat import screen as _S
    monkeypatch.setattr(_S, "is_in_run", lambda *a, **k: False)
    def fake_rec(*_a, **_k):
        calls["rec"] += 1
        return True, "kicked→login→in_run"

    monkeypatch.setattr(R, "ensure_in_run", fake_rec)
    ok = R.ensure_ready(_Ctl(), enter_run=True)
    assert calls["rec"] >= 1, "kicked 必须走恢复链 ensure_in_run()，不能滑到 entry 的 ESC 路线"
    assert ok is True


def test_ensure_ready_recovery_failure_falls_back(monkeypatch):
    """恢复链失败时不谎报成功：继续走原 entry 流程（这里让它最终失败也行，关键是真尝试过）。"""
    R = _R()
    called = {"rec": 0, "entry": 0}
    monkeypatch.setattr(R, "_dismiss_event_panel", lambda *a, **k: None)
    monkeypatch.setattr(R, "_leave_pause_if_any", lambda *a, **k: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "kicked")
    monkeypatch.setattr(R, "ensure_in_run", lambda *a, **k: (called.__setitem__("rec", called["rec"] + 1), (False, "fail"))[1])

    from sr_od.app.div_uni.m7a_compat import screen as S
    monkeypatch.setattr(S, "is_in_run", lambda *a, **k: False)
    from sr_od.app.div_uni.m7a_port import entry as E
    monkeypatch.setattr(E, "navigate_to_mode_select", lambda *a, **k: called.__setitem__("entry", called["entry"] + 1) or False)
    import threading
    class _T:  # 立刻跑完的假线程（避免真的开线程）
        def __init__(self, target=None, daemon=None): self._t = target
        def start(self): pass
        def is_alive(self): return False
    monkeypatch.setattr(threading, "Thread", _T)
    monkeypatch.setattr(R, "_confirm_du_if_needed", lambda *a, **k: None)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)   # 稳定等待循环别真睡 125 秒
    ok = R.ensure_ready(_Ctl(), enter_run=True, retries=0)
    assert called["rec"] >= 1
    assert ok is False


def test_entry_navigate_kicked_shortcuts_to_recovery(monkeypatch):
    R = _R()
    E = _E()
    monkeypatch.setattr(E, "clear_settlement_pages", lambda *a, **k: None)
    from sr_od.app.div_uni.m7a_compat import screen as S
    monkeypatch.setattr(S, "is_in_run", lambda *a, **k: False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "kicked")
    called = {"rec": 0}

    def fake_rec(*_a, **_k):
        called["rec"] += 1
        return True, "kicked→login→in_run"

    monkeypatch.setattr(R, "ensure_in_run", fake_rec)
    ok = E.navigate_to_mode_select(timeout=30.0, enter_run=True)
    assert called["rec"] == 1
    assert ok is True


def test_normalize_to_world_no_esc_on_kicked(monkeypatch):
    """kicked 弹窗上**不许再按 ESC**（旧行为：6 次 ESC，白耗）。"""
    E = _E()
    R = _R()
    presses = []
    from sr_od.app.div_uni.m7a_compat import screen as S
    monkeypatch.setattr(S, "current_screen", lambda *a, **k: "unknown")
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "kicked")
    monkeypatch.setattr(E.auto, "press_key", lambda *a, **k: presses.append(a) or True)
    # ★ 2026-12-26 隔离：`_seen("return_main")` 会走 auto.find_element → 按窗口标题找真游戏窗口截图；
    #   游戏没开就 RuntimeError（测试与环境耦合）。这里钉死「没有结算页」。
    monkeypatch.setattr(E, "_seen", lambda *a, **k: False)
    assert E._normalize_to_world(max_esc=6) is False
    assert presses == [], "被顶下线弹窗上不许按 ESC"


def test_ensure_in_run_hands_over_to_entry_on_main_world(monkeypatch):
    """恢复链走到大世界（_screen_kind=unknown，OneDragon=main）⇒ 立刻交回 entry，不白耗轮次。"""
    R = _R()
    seq = ["kicked", "unknown"]
    calls = {"reset": 0}

    def fake_kind(*_a, **_k):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    def fake_reset(*_a, **_k):
        calls["reset"] += 1
        return False, "timeout"

    monkeypatch.setattr(R, "_screen_kind", fake_kind)
    monkeypatch.setattr(R, "_reset_position_closed", fake_reset)
    from sr_od.app.div_uni.m7a_compat import screen as S
    monkeypatch.setattr(S, "current_screen", lambda *a, **k: "main")
    ok, detail = R.ensure_in_run(max_rounds=3, timeout=1.0)
    assert ok is False
    assert "大世界" in detail
    assert calls["reset"] == 1, "大世界交回后不该再跑下一轮（实测旧行为 3 轮 × 120s）"


def test_agent_cli_is_thin_shell():
    """agent.py 只许是薄壳：不自己发输入、不自己判定；且确实调了那几个唯一实现。"""
    p = ROOT / "tools" / "dbg" / "agent.py"
    src = p.read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            names.add(getattr(f, "attr", None) or getattr(f, "id", None) or "")
    banned = ("_send_key_raw", "_send_click_norm", "_sendinput_click", "_left_click", "press_key",
              "click_element", "mouse_click", "walk", "turn")
    for b in banned:
        assert b not in names, "agent.py 不许自己发输入（%s）" % b
    for need in ("ensure_ready", "_screen_kind", "detect_state",
                 "leave_to_world_via_zzz", "settle_current_run"):
        assert need in names, "agent.py 没有调 %s" % need
    # 只读命令 status 不许有写动作（按调用名判，别用子串 —— "return" 含 "turn"）
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "cmd_status")
    status_calls = {getattr(c.func, "attr", None) or getattr(c.func, "id", None) or ""
                    for c in ast.walk(fn) if isinstance(c, ast.Call)}
    for b in banned:
        assert b not in status_calls, "status 必须只读（%s）" % b
