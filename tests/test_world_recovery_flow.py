# -*- coding: utf-8 -*-
"""flow 的「局外」兜底：world_entrance/main/guide… ⇒ 走 entry 入口链回局内。

2026-12-17 run20 实机：重置中途退出后停在 `world_entrance`，flow 只回「单步暂不处理」
⇒ 16:18→16:19 每 13s 一步，空转到 25 分钟上限。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_flow_world_entrance_calls_entry_chain(monkeypatch):
    from sr_od.app.div_uni.m7a_port import entry as E
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = []
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "world_entrance", raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(E, "navigate_to_mode_select",
                        lambda *a, **k: calls.append((a, k)) or True)
    out = R._flow_step_once_raw()
    assert calls, f"world_entrance 必须走入口链回局内，实际返回：{out}"
    assert "world_entrance" in out


def test_flow_login_uses_ensure_in_run(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = []
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "login", raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "ensure_in_run", lambda *a, **k: calls.append(1) or (True, "stub"))
    out = R._flow_step_once_raw()
    assert calls, f"login/kicked 必须走 ensure_in_run 恢复链，实际返回：{out}"
    assert "login" in out
