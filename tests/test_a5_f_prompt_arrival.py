# -*- coding: utf-8 -*-
"""A5 回归：走门分支必须**先看 F 标签「随意门」**，再谈门宽/居中。

依据（三条）：
1) M7A 参考实现：F 提示出现时门宽 153~262px（runner.py L6447 原注释）；
   我们实测走到 910px 还在「走一步」⇒ 每区白耗约 40 秒。
2) 09:47:54 实机：F 提示='随意门' ⇒ 按 F 成功过区。
3) 全库 OCR（366 帧）：有「随意门」的 6 帧全部读对、0 例残字。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

RUNNER = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _door_block() -> str:
    src = RUNNER.read_text(encoding="utf-8")
    # ★ 2026-12-30：优化 14 把条件扩成 `... and _door_box and not _has_event_now:` —— 锚点去掉冒号
    start = src.index('if _door_state == "open" and _door_box')
    # 2026-12-13：闭眼分支的条件已扩成 `in ("closed", "unknown")`，锚点同步
    end = src.index('if _door_state in ("closed", "unknown")', start)
    return src[start:end]


def test_f_label_checked_before_centering():
    """F 标签判定必须出现在门宽/居中判断之前（否则又走 7 步）。"""
    block = _door_block()
    i_label = block.index("_is_random_door_label")
    i_center = block.index("_err_d")
    assert i_label < i_center, "F 标签判定必须排在居中判断之前"


def test_uses_existing_predicates_only():
    """只复用既有实现，不许新写第二套（唯一实现原则）。"""
    block = _door_block()
    for name in ("_is_random_door_label", "_press_f_series", "_prompt_label"):
        assert name in block, f"应复用既有实现 {name}"
    # 不许自己写"随意门"字面量比较（那是 is_door_label 的职责）
    assert '"随意门"' not in block, "走门分支里不该出现裸字符串比较，用 is_door_label()"


def test_press_result_is_checked():
    """按 F 的返回值必须被检查，失败要退回兜底逻辑。"""
    block = _door_block()
    assert "if _press_f_series(" in block, "必须检查按 F 的返回值"
    assert "未生效" in block, "按 F 没生效时要有日志并退回兜底"


def test_door_label_predicate_is_strict():
    """_is_random_door_label 必须严格匹配「随意门」：事件/战利品/结束 都不算门。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    assert R._is_random_door_label("随意门")
    assert R._is_random_door_label("[F] 随意门")
    for other in ("事件", "战利品", "结束", "退出", "", "造物调试台", "差分宇宙"):
        assert not R._is_random_door_label(other), f"{other!r} 不该被判成门标签"


def test_label_noise_does_not_trigger():
    """OCR 噪声（装饰点 '••••'、单个 'F'）不得被判成门标签。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    for noise in ("••••", "F", "F|", "随", "门"):
        assert not R._is_random_door_label(noise), f"噪声 {noise!r} 不该触发按 F"
