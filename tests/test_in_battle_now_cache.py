# -*- coding: utf-8 -*-
"""优化 8（2026-12-30）：`_in_battle_now()` 按**帧对象**缓存结果（同一帧重复问不重做 crop OCR ~1.3s）。

一步里 `_flow_step_once_raw` / `_battle_step` 开怪循环会问好几次；帧换了（动作后 `_obs_invalidate`）
自然重算；`_ocr_frame_norm` 被测试替换时不缓存（照旧现算）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_in_battle_now_cached_per_frame(monkeypatch):
    R = _R()
    calls = []
    f1, f2 = object(), object()
    cur = {"f": f1}
    monkeypatch.setattr(R, "_frame_grab", lambda: cur["f"])
    monkeypatch.setattr(R, "_in_battle_now_uncached", lambda: calls.append(1) or True)
    R._BATTLE_NOW_CACHE["obj"] = None
    assert R._in_battle_now() is True
    assert R._in_battle_now() is True
    assert len(calls) == 1, "同一帧应只算一次"
    cur["f"] = f2
    R._in_battle_now()
    assert len(calls) == 2, "帧换了必须重算"


def test_in_battle_now_bypasses_cache_when_ocr_rows_injected(monkeypatch):
    R = _R()
    calls = []
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: [])   # 测试注入 rows 口径
    monkeypatch.setattr(R, "_in_battle_now_uncached", lambda: calls.append(1) or False)
    monkeypatch.setattr(R, "_frame_grab", lambda: object())
    R._in_battle_now()
    R._in_battle_now()
    assert len(calls) == 2, "_ocr_frame_norm 被替换时照旧现算（不缓存）"
