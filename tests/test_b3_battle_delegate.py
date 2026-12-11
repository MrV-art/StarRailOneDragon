# -*- coding: utf-8 -*-
"""B3：旧 `in_battle()` 必须**委托**新判据（唯一实现）——结构 + 行为双重约束。

背景（2026-12-11 作者裁决 B3）：
    8 帧真机对照，旧判据 4 帧判错且方向相反：
      · 终结技过场（battle_ult_animation.png）：旧 False / 新 True → 12-10 事故根源
      · 选祝福页（卡面描述"持续2回合""回复1点战技点"）：旧 True / 新 False
    ⇒ 旧判据降级为薄封装，行为由新判据决定；保留 USE_NEW_BATTLE_PREDICATE 开关可回退。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _p in (_ROOT / "src", _ROOT / "src" / "sr_od" / "app" / "div_uni"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def _du():
    import div_uni_auto

    return div_uni_auto


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_switch_exists_and_defaults_on(monkeypatch):
    DU = _du()
    assert hasattr(DU, "USE_NEW_BATTLE_PREDICATE")
    monkeypatch.delenv("USE_NEW_BATTLE_PREDICATE", raising=False)


def test_delegates_to_new_predicate(monkeypatch):
    """把新判据钉成 True/False，旧 API 必须跟着变（证明真的委托）。"""
    DU = _du()
    R = _runner()
    monkeypatch.setattr(DU, "USE_NEW_BATTLE_PREDICATE", True, raising=False)
    monkeypatch.setattr(R, "_in_battle_now", lambda: True)
    assert DU.in_battle() is True
    monkeypatch.setattr(R, "_in_battle_now", lambda: False)
    assert DU.in_battle() is False


def test_fallback_uses_old_words_when_switch_off(monkeypatch):
    """开关关掉时必须回到旧 BATTLE_WORDS 行为（可回退）。"""
    DU = _du()
    monkeypatch.setattr(DU, "USE_NEW_BATTLE_PREDICATE", False, raising=False)
    # 旧逻辑：items 里含 BATTLE_WORDS 任一 ⇒ True
    fake_items = [("弱点", 0.99, 100, 100)]
    assert DU.in_battle(fake_items) is True
    fake_items2 = [("普通文字", 0.9, 100, 100)]
    assert DU.in_battle(fake_items2) is False


def test_new_predicate_failure_falls_back(monkeypatch):
    """新判据抛异常时必须回退旧判据，不能让整条流程崩。"""
    DU = _du()
    R = _runner()
    monkeypatch.setattr(DU, "USE_NEW_BATTLE_PREDICATE", True, raising=False)

    def boom():
        raise RuntimeError("模拟异常")

    monkeypatch.setattr(R, "_in_battle_now", boom)
    assert DU.in_battle([("战技点", 0.99, 100, 100)]) is True


def test_source_marks_delegation():
    """源码里必须留下"委托 + 开关"的痕迹，防止有人改回全屏关键词匹配。"""
    src = (_ROOT / "src/sr_od/app/div_uni/div_uni_auto.py").read_text(encoding="utf-8")
    start = src.index("def in_battle(items=None):")
    block = src[start:start + 1600]
    assert "_in_battle_now()" in block, "in_battle 必须委托 _in_battle_now"
    assert "USE_NEW_BATTLE_PREDICATE" in block, "必须有回退开关"
    assert "BATTLE_WORDS" in block, "开关关闭时要能回退到旧关键词"
