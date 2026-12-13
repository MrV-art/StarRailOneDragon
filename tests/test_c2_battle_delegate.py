# -*- coding: utf-8 -*-
"""C2：旧路径的**战斗段**委派唯一实现 `runner._battle_step()`（作者 2026-12-14）。

为什么（与 C1 同一条理由）：
    旧 `_v4_clear_by_kind` 的战斗分支自己维护一套「无敌人记忆 / 门眼让位 / 假战斗熔断」，
    与新路径 `_battle_step()` 是**两套判据**。今天 13/13 首领区的 `UnboundLocalError`
    恰好发生在新路径那份里，而旧路径还在跑 ⇒ 两边行为不一致、改一处只有一边生效。

契约：
    * 开关 `USE_NEW_BATTLE_STEP`，默认 **1**（与 C1 的 `USE_NEW_AREA_STEP` 同风格）；
    * 设 `0` 回退旧的「秘技 + 一直往前走撞怪」实现（保留作回退与对照）；
    * 新路径返回「交给走门分支」⇒ 本函数返回 **False**（让上层找门）；
      其余（真动了手）⇒ 返回 **True**（让上层重查状态）；
    * 新路径抛异常 ⇒ **回退旧实现**并记日志（不许静默跳过）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_switch_exists_and_defaults_on():
    """开关必须存在、默认 1，且名字与环境变量一致。"""
    text = _src()
    assert 'USE_NEW_BATTLE_STEP = os.environ.get("USE_NEW_BATTLE_STEP", "1")' in text


def _delegate_block() -> str:
    """取「委派分支自身」的代码（从 if 到 except 之前），不含后面的旧实现。"""
    text = _src()
    i = text.index("if USE_NEW_BATTLE_STEP:")
    j = text.index("except Exception as _e_bt", i)
    return text[i:j]


def test_delegation_calls_single_implementation():
    block = _delegate_block()
    assert "_R._battle_step()" in block, "必须调用唯一实现 _battle_step"
    # 委派分支里不许自己再写一套开怪逻辑
    assert "enemy_card_present()" not in block
    assert "technique_covers_enemy" not in block


def test_handoff_maps_to_false():
    """「交给走门分支」⇒ 返回 False（让位给找门）。"""
    block = _delegate_block()
    assert 'return "交给走门分支" not in (_bt_txt or "")' in block


def test_exception_falls_back_to_old_impl():
    """异常必须回退旧实现并记日志，不许静默跳过。"""
    text2 = _src()
    i = text2.index("if USE_NEW_BATTLE_STEP:")
    block = text2[i:i + 1400]
    assert "except Exception as _e_bt" in block
    assert "回退旧实现" in block


def test_old_impl_still_reachable_when_switch_off():
    """开关关掉后旧实现（秘技/撞怪）仍在，属于回退路径。"""
    text = _src()
    i = text.index("if USE_NEW_BATTLE_STEP:")
    tail = text[i:i + 6000]
    assert "enemy_card_present()" in tail, "旧实现必须仍可达（回退用）"
