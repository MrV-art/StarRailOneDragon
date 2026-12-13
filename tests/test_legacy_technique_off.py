# -*- coding: utf-8 -*-
"""护栏：legacy「秘技 + 红环」打法默认关闭（作者 2026-12-13 裁决 B）。

实测事故（2026-12-13 11:40 `_v4_clear_by_kind` 战斗区）：
    秘技三次都没生效（图标变化 0.02~0.23，阈值 4.0）
    红环检测 0 个，但同一段日志里又出现「看到红圈（已罩住）⇒ 原地等战斗」（假阳性）
    ⇒ 「仍没罩住 ⇒ 往前走 0.5 秒」空转 41 秒，最后还在原地

关闭后：不按 E（不耗秘技点）、不看红圈，直接朝前走撞怪。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)

SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"


def _du():
    import div_uni_auto

    return div_uni_auto


def test_switch_defaults_off():
    """默认必须是关（作者裁决 B）。"""
    assert _du().USE_LEGACY_TECHNIQUE is False


def test_use_technique_returns_false_when_disabled():
    """关掉时 use_technique() 必须直接返回 False（不按 E）。"""
    DU = _du()
    before = list(DU._E_USED)          # 是单元素列表（[区域序号]），不是 dict
    got = DU.use_technique()
    assert got is False, "关掉时仍返回 True ⇒ 还会按 E"
    assert list(DU._E_USED) == before, "关掉时不该写「本区域已放过」标记"


def test_source_short_circuits_before_pressing_e():
    """源码结构：短路必须在 `use_technique_verified()` 之前。"""
    text = SRC.read_text(encoding="utf-8")
    i_guard = text.find("if not USE_LEGACY_TECHNIQUE:")
    i_verified = text.find("use_technique_verified()")
    assert i_guard > 0 and i_verified > 0
    assert i_guard < i_verified, "短路写在按 E 之后 ⇒ 等于没关"


def test_battle_area_skips_ring_detection_when_off():
    """战斗区分支：关掉时不许调用 technique_covers_enemy()。"""
    text = SRC.read_text(encoding="utf-8")
    assert "_tech_on = USE_LEGACY_TECHNIQUE" in text
    assert "(False, []) if not _tech_on else technique_covers_enemy()" in text, \
        "循环里的红环判定没有 gate ⇒ 假阳性仍会站着不动"
