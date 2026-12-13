# -*- coding: utf-8 -*-
"""C1 收口的回归：run() 区域段优先走新决策链，旧 clear_area 退到开关后。

背景（2026-12-13 全天实机）：`clear_area(h)` 是 457 行黑盒，当天所有卡死都在它里面
（门眼缩图误判「闭眼」、秘技空转、无敌人盲走、状态误判）。新路径单步已实测走通
「居中 → 走一步 → F 提示『随意门』→ 按 F 成功」，因此把区域段交给它。

本测试**只看源码结构与开关语义**（不跑游戏）：
  ① 开关存在且默认开；
  ② 区域段必须先调 `_flow_step_once_raw()`，`clear_area(h)` 必须落在它**之后**；
  ③ 出口映射：`BLOCKED` 前缀 ⇒ return 4（交人工）；界面态 ⇒ continue；
  ④ 旧实现 `clear_area` / `_v4_clear_by_kind` **没被删**（可回退）；
  ⑤ 新路径异常 ⇒ 回退旧 clear_area（不许直接把流程炸掉）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)

SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_switch_defaults_on():
    import div_uni_auto as DU

    assert DU.USE_NEW_AREA_STEP is True


def test_new_step_called_before_clear_area():
    """源码顺序：新路径调用必须出现在 clear_area(h) 之前（优先走新）。"""
    text = _src()
    i_new = text.find("_flow_step_once_raw()")
    i_old = text.find("if clear_area(h):")
    assert i_new > 0, "找不到 _flow_step_once_raw() 调用"
    assert i_old > 0, "找不到 clear_area(h) 调用"
    assert i_new < i_old, "新路径调用排在 clear_area 之后 ⇒ 等于没切"


def test_blocked_is_mapped_to_exit_code():
    """新路径返回 BLOCKED* 必须转成"交人工"（return 4），不许静默继续。"""
    text = _src()
    blk_start = text.find("if USE_NEW_AREA_STEP:")
    assert blk_start > 0
    blk = text[blk_start:blk_start + 2000]
    assert "startswith('BLOCKED')" in blk, "没有识别 BLOCKED 前缀"
    assert "return 4" in blk, "BLOCKED 没有转成返回码 4"


def test_ui_state_hands_over_to_state_branch():
    """出现选卡/祝福等界面时，必须 continue 让上面的状态分支接管。"""
    text = _src()
    blk_start = text.find("if USE_NEW_AREA_STEP:")
    blk = text[blk_start:blk_start + 2000]
    assert "_in_area_now(_st_area)" in blk, "没有用状态机判断界面归属"
    assert "continue" in blk


def test_falls_back_when_new_step_raises():
    """新路径抛异常 ⇒ 回退旧 clear_area（_r_area=None 后继续往下走）。"""
    text = _src()
    blk_start = text.find("if USE_NEW_AREA_STEP:")
    blk = text[blk_start:blk_start + 2000]
    assert "_r_area = None" in blk, "异常时没有置空（会带着半成品继续）"
    assert "回退旧 clear_area" in blk, "缺少回退日志"


@pytest.mark.parametrize("name", ["def clear_area(", "def _v4_clear_by_kind("])
def test_legacy_area_functions_kept(name):
    """旧实现不许删（开关回退要用）。"""
    assert name in _src(), f"{name} 被删了 ⇒ 无法回退"
