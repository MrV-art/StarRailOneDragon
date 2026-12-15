# -*- coding: utf-8 -*-
"""「小游戏介绍界面」= 点击空白处关闭（2026-12-15，作者报的一条龙失败原因）。

现场：差分宇宙「冒险」区开小游戏（截图里的「抓扑满挑战」），弹出介绍面板，
底部写着「点击空白处关闭」。它**盖在大世界 HUD 上**。

旧行为（实机 2026-12-15 04:06 / 06:12 各卡 30 分钟、1800s 超时）：
  `SimUniExit.check_screen` 调 `get_sim_uni_screen_state(in_world=True, battle=True,
  battle_fail=True)` —— **没传 `empty_to_close=True`**，而且 `empty_to_close` 的判在
  `is_normal_in_world` 之后 ⇒ 这个界面被判成「大世界 / 战斗」⇒ 只会循环
  `打开菜单 ↔ 点击结算`。

修法：
  1. `get_sim_uni_screen_state`：`empty_to_close` 判到 `in_world` **之前**；
  2. `SimUniExit.check_screen` 传 `empty_to_close=True`，并新增
     `EMPTY_TO_CLOSE` 分支 → 点「点击空白处关闭」→ `round_wait` 重新判。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FIXTURE = ROOT / "tests" / "data" / "minigame_intro__抓扑满挑战.png"


@pytest.fixture(scope="module")
def ctx():
    from sr_od.context.sr_context import SrContext

    c = SrContext()
    c.init_by_config()
    return c


def _screen():
    """实机截图（2560×1152 手机图）→ 归一化到 1920×1080（OneDragon 的标准坐标）。"""
    img = cv2.imdecode(np.fromfile(str(FIXTURE), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None, f"读不到用例图 {FIXTURE}"
    return cv2.resize(img, (1920, 1080))


def test_fixture_is_empty_to_close(ctx):
    """`点击空白处关闭` 的区域 OCR 能命中 ⇒ 这个界面能被 `is_empty_to_close` 认出来。"""
    from sr_od.application.sim_universe import sim_uni_screen_state as SS

    assert SS.is_empty_to_close(ctx, _screen()) is True


def test_screen_state_checks_empty_to_close_before_world(ctx):
    """**关键顺序**：盖在大世界 HUD 上的「点击空白处关闭」必须先判。

    用真实截图：`empty_to_close=True` ⇒ 拿到「点击空白处关闭」，
    不传时（旧调用）⇒ 会落到「战斗」（这就是一条龙卡住的那条路）。
    """
    from sr_od.application.sim_universe import sim_uni_screen_state as SS

    st = SS.ScreenState
    img = _screen()
    assert SS.get_sim_uni_screen_state(
        ctx, img, in_world=True, battle=True, battle_fail=True,
        empty_to_close=True) == st.EMPTY_TO_CLOSE.value
    # 旧调用（不传 empty_to_close）应仍然是「战斗」—— 证明是少了这个开关+顺序
    assert SS.get_sim_uni_screen_state(
        ctx, img, in_world=True, battle=True, battle_fail=True) == "战斗"


def test_sim_uni_exit_handles_empty_to_close():
    """`SimUniExit.check_screen` 必须传 empty_to_close=True 并且有 EMPTY_TO_CLOSE 分支。"""
    from sr_od.application.sim_universe.operations import sim_uni_exit as E

    src = Path(E.__file__).read_text(encoding="utf-8")
    i = src.index("def check_screen")
    j = src.index("def open_menu")
    body = src[i:j]
    assert "empty_to_close=True" in body, "check_screen 必须让 empty_to_close 判参进来"
    assert "EMPTY_TO_CLOSE" in body, "必须有 EMPTY_TO_CLOSE 分支"
    assert "点击空白处关闭" in body, "必须点「点击空白处关闭」"
    # 顺序：empty_to_close 判在 in_world 之前
    from sr_od.application.sim_universe import sim_uni_screen_state as SS

    st = Path(SS.__file__).read_text(encoding="utf-8")
    assert st.index("if empty_to_close and is_empty_to_close(ctx, screen):") \
        < st.index("if in_world and common_screen_state.is_normal_in_world(ctx, screen):")

def test_blank_area_is_the_matched_one(ctx):
    """★ 2026-12-15（作者）：「点空白处」要**点命中的那个框**。

    本图只有 `点击空白处关闭2` 命中（rect 848,720-1065,857，框住文字）；
    `点击空白处关闭`（rect 876,878-1048,1026）中心在下面（会点到黑条/人物），OCR 不命中。
    """
    from sr_od.application.sim_universe import sim_uni_screen_state as SS

    assert SS.get_empty_to_close_area(ctx, _screen()) == '点击空白处关闭2'


def test_click_uses_matched_area():
    """点的是 `get_empty_to_close_area()` 返回的那个区域，不是写死的第一个。"""
    from sr_od.application.sim_universe.operations import sim_uni_exit as E
    from sr_od.application.sim_universe.operations import sim_uni_enter_fight as F

    for mod in (E, F):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "get_empty_to_close_area(" in src, f"{mod.__name__} 应该用命中的区域"
        # 在 EMPTY_TO_CLOSE 分支里必须是「点命中的那个」
        i = src.index("EMPTY_TO_CLOSE")
        assert "get_empty_to_close_area" in src[i:i + 500], "EMPTY_TO_CLOSE 分支要用命中的区域"
