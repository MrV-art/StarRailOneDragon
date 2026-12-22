# -*- coding: utf-8 -*-
"""识别集（set）· 第十一组：**敌人名牌**（detector=enemy_nameplate，30 帧 30/30）。

对象 = 画面顶部敌人名牌（`runner._see_enemy()` = 模板 nameplate_bar/z + OCR 两级，OR 起来）。
样本 30（`tests/data/sets/enemy_plate/samples.json`，整帧在 `tests/data/enemy_plate/frames/`）：
  · 15 张有名牌（日志「确认有敌人」帧；人工看 contact sheet `debug/shots/enemy_hit_sheet.jpg` 确认）；
  · 15 张无名牌 = 日志「未见到敌人」帧 14（去掉 2 张战斗画面）+ 1 张 `hit_14_0353_182143`
    （日志「确认有敌人」但截图上顶部没有名牌 → 真值标 none；它其实是生产判据的假阳性帧）。

断言：① set 是 detector=enemy_nameplate、30 样本 15 正；② **30/30 全对**；
③ 守卫：detector 走的是 `_see_enemy`（模板+OCR OR），不是 `_see_enemy_fast`
（快模板单走实测 27/30：漏 3 张 boss 名牌 — 等级95 不死祸源等）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SETS = "tests/data/sets/enemy_plate"
SAMPLES = "tests/data/sets/enemy_plate/samples.json"


def _RS():
    from sr_od.app.div_uni.m7a_port import recog_sets

    return recog_sets


def test_set_and_samples_loaded():
    S = _RS()
    specs = S.load_sets(SETS)
    assert set(specs) == {"enemy_nameplate"}, sorted(specs)
    spec = specs["enemy_nameplate"]
    assert spec["kind"] == "detector" and spec["detector"] == "enemy_nameplate"
    samples = S.load_samples(SAMPLES)
    pos = [s for s in samples if s["truth"] == "enemy_nameplate"]
    assert len(samples) == 30, len(samples)
    assert len(pos) == 15, len(pos)


def test_confusion_all_correct(monkeypatch):
    # ★ 2026-12-22：实机隔离 —— `_see_enemy()` 的模板腿 (auto.find_element) 读**实时屏**：
    #   游戏停在局内战斗区、画面上有敌人名牌 ⇒ 30/30 全被判 enemy_nameplate（测试假失败）。
    #   这里关掉实时屏那条腿；模板腿（fast）/OCR 腿用的是注入的样本帧（_frame_grab）。
    from sr_od.app.div_uni.m7a_compat import auto as _auto
    monkeypatch.setattr(_auto, "find_element", lambda *a, **k: None, raising=False)
    S = _RS()
    rep = S.confusion(S.load_sets(SETS), S.load_samples(SAMPLES))
    bad = [r for r in rep["rows"] if r["truth"] != (r["pred"] or "none")]
    assert not bad, S.format_report(rep)
    assert rep["correct"] == 30, rep["correct"]


def test_detector_uses_full_see_enemy_not_fast_only():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "recog_sets.py").read_text(
        encoding="utf-8")
    i = src.index('det == "enemy_nameplate"')
    body = src[i:i + 1200]
    assert "_R._see_enemy()" in body, "必须委托生产 _see_enemy（模板+OCR OR）"
    assert "_see_enemy_fast" not in body, "不许只走快模板 _see_enemy_fast（27/30，漏 boss 名牌）"
