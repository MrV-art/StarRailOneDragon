# -*- coding: utf-8 -*-
"""boss 名牌 OCR 兜底（2026-12-20 作者裁定 B）。

背景：`_see_enemy_fast`（nameplate_bar/z 模板）在 30 帧 enemy_plate 集实测 TP12/FN3/FP0，
  漏的 3 张全是 boss/精英名牌（等级87凶梦传染 / 等级88黑日狮鹫 / 等级95示死祸源：）；
  `_see_enemy()`（模板+OCR）30/30。
修：新增 `_see_enemy_fast_or_ocr()`（fast 没命中再走 `_see_enemy_ocr()`），
  换掉 4 个「见怪就停」快模板-only 调用点：
  `_scan_enemy_by_turning` / `_walk_f_gated` / `_approach_door_until_f` / `_check_divergent_z`；
  `_walk_f_gated` 的 0.2s 轮询里 OCR 兜底按 ≥1.0s 节流（不拖慢走位）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _body(name: str) -> str:
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    i = src.index("def " + name + "(")
    nxt = src.find("\ndef ", i + 4)
    return src[i:] if nxt < 0 else src[i:nxt]


def test_helper_fast_hit_skips_ocr(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_see_enemy_fast", lambda: True)

    def _boom():
        raise AssertionError("fast 命中时不该走 OCR")

    monkeypatch.setattr(R, "_see_enemy_ocr", _boom)
    assert R._see_enemy_fast_or_ocr() is True


def test_helper_falls_back_to_ocr(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_see_enemy_fast", lambda: False)
    called = {"n": 0}

    def _ocr():
        called["n"] += 1
        return True

    monkeypatch.setattr(R, "_see_enemy_ocr", _ocr)
    assert R._see_enemy_fast_or_ocr() is True
    assert called["n"] == 1


def test_helper_ocr_false_or_exception_is_false(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_see_enemy_fast", lambda: False)
    monkeypatch.setattr(R, "_see_enemy_ocr", lambda: False)
    assert R._see_enemy_fast_or_ocr() is False

    def _bad():
        raise RuntimeError("ocr down")

    monkeypatch.setattr(R, "_see_enemy_ocr", _bad)
    assert R._see_enemy_fast_or_ocr() is False


def test_the_four_sites_use_fast_or_ocr_not_fast_only():
    for name in ("_scan_enemy_by_turning", "_walk_f_gated", "_approach_door_until_f",
                 "_check_divergent_z"):
        body = _body(name)
        assert "_see_enemy_fast_or_ocr()" in body, f"{name} 必须加 OCR 兜底"
        if name != "_walk_f_gated":   # walk_f：每 0.2s 快模板 + ≥1.0s 节流的 OCR 兜底（两者都在）
            assert "_see_enemy_fast()" not in body, f"{name} 不该再有快模板-only 的判据"
