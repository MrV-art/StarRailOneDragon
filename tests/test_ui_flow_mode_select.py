# -*- coding: utf-8 -*-
"""回归：模式选择 / 跨周确认框（docs/状态机.md 的 du_mode_select / du_confirm）。

2026-12-10 事故：ui_flow 漏了这两个状态 ⇒ 判成 unknown ⇒ 落到 legacy 老路去点
「开始游戏」(主页按钮，此页没有) 与「周期演算」，空转 4 分钟。
文档早就定：模式选择 → 点「继续进度」→ 跨周确认 → 点「确认」→ 局内。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

#: 实机 2026-12-10 08:38 的整屏 OCR（模式选择页，周期演算已过期）
MODE_SELECT_TEXT = (
    "差分宇宙|模式选择|常规演算|当前星阶|X9|智械帝皇|进行中|周期演算|3天19小时|"
    "周期演算未完成|拟合等级已到上限|已过期|结束并结算|继续进度|位面饰品提取|UID:100004014"
)
#: 点「继续进度」后弹出的跨周确认框
CONFIRM_TEXT = (
    "提示|当前存档非本周演算进度，进度所在玩法已过期，仍可获得拟合值和「模拟宇宙」"
    "|积分，确定继续进度吗？|取消|确认|UID:100004014"
)


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def test_mode_select_recognized():
    assert _flow().classify(MODE_SELECT_TEXT) == "du_mode_select"


def test_confirm_dialog_recognized():
    assert _flow().classify(CONFIRM_TEXT) == "du_confirm"


def test_mode_select_has_continue_row():
    flow = _flow()
    row = next((r for r in flow.EXIT if r[0] == "du_mode_select"), None)
    assert row is not None, "EXIT 缺 du_mode_select 出边"
    assert row[2][0] == "text" and row[2][1] == "continue", f"动作应为点继续进度，实际 {row[2]}"
    assert row[3] == "du_confirm"


def test_confirm_row_goes_into_run():
    flow = _flow()
    row = next((r for r in flow.EXIT if r[0] == "du_confirm"), None)
    assert row is not None, "EXIT 缺 du_confirm 出边"
    assert row[2][0] == "text" and row[2][1] == "confirm"
    assert row[3] == "in_run"


def test_mode_select_never_settles():
    """作者明令：任何自动路径都不许点「结束并结算」。"""
    flow = _flow()
    for state, keys, action, _nxt in flow.EXIT:
        assert "结束并结算" not in str(keys), f"{state} 行把「结束并结算」当判据"
        assert "结束并结算" not in str(action), f"{state} 行把「结束并结算」当动作"
