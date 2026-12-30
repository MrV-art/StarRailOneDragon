# -*- coding: utf-8 -*-
"""优化 7（2026-12-30）：`_battle_step` 开怪循环的阶段行改读**我们帧的裁剪 OCR**（`_stage_key_frame`）。

实机 08:15：7 次「贴近+平A」—— 每次 `k = _stage_key()` 都走 auto 通道 `_stage_text()`（~2.9s）
⇒ 光阶段行 OCR 就 ~20s。改走 `_stage_text_from_frame(_frame_grab())`（0.3s，同 `_our_loop`），
回退规则同 opt6：裁 OCR 空 / 残串（含 位面 或 /）才回退旧通道；读到别的文字（标题等）⇒ 这帧没阶段行。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _no_fallback(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该回退")))


def test_stage_key_frame_parses_crop(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda: "FRAME")
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: "（6/13）第一位面-战斗")
    _no_fallback(monkeypatch)
    k = R._stage_key_frame()
    assert k is not None and k[0] == "6" and k[1] == "13" and k[3] == "战斗"


def test_stage_key_frame_falls_back_on_empty(monkeypatch):
    R = _R()
    calls = []
    monkeypatch.setattr(R, "_frame_grab", lambda: "FRAME")
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: "")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: calls.append(1) or ("6", "13", "?", "战斗"))
    assert R._stage_key_frame() == ("6", "13", "?", "战斗")
    assert calls == [1]


def test_stage_key_frame_unparseable_falls_back(monkeypatch):
    """残串（数字有位面但缺区域名 ⇒ `_parse_stage` None）→ 回退旧通道。"""
    R = _R()
    calls = []
    monkeypatch.setattr(R, "_frame_grab", lambda: "FRAME")
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: "（6/13）第一位面")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: calls.append(1) or ("6", "13", "?", "战斗"))
    assert R._stage_key_frame() == ("6", "13", "?", "战斗")
    assert calls == [1]


def test_stage_key_frame_non_stage_text_falls_back(monkeypatch):
    """裁区读到非阶段行文字（经 `_norm_stage_text` 变空）→ 行为不降级：回退旧通道。"""
    R = _R()
    calls = []
    monkeypatch.setattr(R, "_frame_grab", lambda: "FRAME")
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: "选择祝福")
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: calls.append(1) or None)
    assert R._stage_key_frame() is None
    assert calls == [1]


def test_battle_step_uses_frame_key_not_auto_channel():
    src = RUNNER.read_text(encoding="utf-8")
    i = src.index("def _battle_step(")
    j = src.index("\ndef ", i + 10)
    seg = src[i:j]
    assert "key0 = _stage_key_frame()" in seg
    assert "k = _stage_key_frame()" in seg
    assert "k = _stage_key()" not in seg, "开怪循环又回 auto 通道 OCR 了（~2.9s/次）"
