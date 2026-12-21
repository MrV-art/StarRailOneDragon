# -*- coding: utf-8 -*-
"""2026-12-21（作者裁定 A）：看到白名单 F 提示 ⇒ **立刻按 F**，不再重读两遍 OCR。

12/13 休整（10:26:01）：0320 帧读到「随意门」时人还在滑；_press_f_series 里又读两遍
（_prompt_label ×2 + _stage_key）要 1~2 s，F 落地时人已出门的交互范围（0321 帧已在画架边）
⇒ BLOCKED_F_NO_EFFECT。修：`label_hint` 在白名单内时直接当凭据、跳过重读。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(_HERE.parent / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _fake_time(monkeypatch):
    import time as _real

    monkeypatch.setattr(_R(), "time", types.SimpleNamespace(sleep=lambda s: None,
                                                            monotonic=_real.monotonic))


def test_hint_path_skips_prompt_reread(monkeypatch):
    R = _R()
    assert R._should_press_f("随意门"), "白名单前提：随意门 必须算可按"
    calls = {"prompt": 0, "keys": []}

    def _prompt(*a, **k):
        calls["prompt"] += 1
        return "随意门"

    monkeypatch.setattr(R, "_prompt_label", _prompt)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None)
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "")
    monkeypatch.setattr(R, "_stage_invalidate", lambda *a, **k: None)
    monkeypatch.setattr(R, "_event_close_pos", lambda *a, **k: None)
    monkeypatch.setattr(R, "_send_key_raw", lambda *a, **k: calls["keys"].append(a[0]) or True)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None)
    _fake_time(monkeypatch)
    ok = R._press_f_series(key0="k", label_hint="随意门")
    assert ok is True
    assert calls["prompt"] == 0, "给了白名单 label_hint ⇒ 不该再读 _prompt_label"
    assert "f" in calls["keys"], "必须真的按了 F"


def test_hint_not_whitelisted_is_still_rejected(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_prompt_label", lambda *a, **k: "")
    monkeypatch.setattr(R, "_send_key_raw", lambda *a, **k: False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None)
    assert R._press_f_series(key0="k", label_hint="这不是标签") is False


def test_source_fast_path_present():
    src = (_HERE.parent / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    assert "_hint_ok" in src and "_label = label_hint" in src
