# -*- coding: utf-8 -*-
"""**重置闭环的离线仿真测试**（不连游戏）。

覆盖作者实测过的真实 bug：
  · 疯狂按 ESC（in_run 分支没有防抖 / 焦点没确认）
  · 点弹窗**正文**而不是「继续进度」按钮（子串匹配）
  · 停在 unknown 空转（没有 phone_menu / world_entrance / du_confirm 状态）

每个用例从某个界面出发，跑**真实的** `_reset_position_closed()`，
断言：最后回到 `in_run`、动作次数在预算内、且没有点不存在的按钮。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))     # 让 `sim` 包可导入（pytest 的 rootdir 可能是仓库根）
sys.path.insert(0, str(ROOT / "src"))

from sim.fake_game import FakeGame, install  # noqa: E402


@pytest.fixture()
def game():
    g, restore = install()
    yield g
    restore()


STATES = ["in_run", "pause", "world_entrance", "du_home", "du_confirm", "phone_menu"]


@pytest.mark.parametrize("start", STATES)
def test_reset_reaches_in_run(game, start):
    from sr_od.app.div_uni.m7a_port import runner as R

    game.state = start
    ok, detail = R._reset_position_closed(timeout=8.0)
    assert ok, f"从 {start} 出发没回到局内：{detail}；动作={game.actions[:20]}"
    assert game.state == "in_run"


@pytest.mark.parametrize("start", ["in_run", "pause"])
def test_no_esc_spam(game, start):
    """ESC 不能被连续按几十次（作者看到过 61 次）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    game.state = start
    R._reset_position_closed(timeout=8.0)
    assert game.count("key:esc") <= 3, f"ESC 按了 {game.count('key:esc')} 次：{game.actions[:20]}"


@pytest.mark.parametrize("start", STATES)
def test_never_clicks_missing_button(game, start):
    """不许点当前界面上不存在的按钮（典型：弹窗里点「继续进度」）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    game.state = start
    R._reset_position_closed(timeout=8.0)
    stray = [a for a in game.actions if a.startswith("click:@")]
    assert not stray, f"点了画面上不存在的按钮（坐标点击）：{stray[:8]}"


def test_unknown_does_not_press_anything():
    """unknown 状态只等待，绝不按键（否则在世界里就是开/关菜单死循环）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    g, restore = install(game=FakeGame(state="unknown"))
    try:
        R._reset_position_closed(timeout=3.0)
        assert g.count("key:") == 0, f"unknown 下按了键：{g.actions[:10]}"
    finally:
        restore()
