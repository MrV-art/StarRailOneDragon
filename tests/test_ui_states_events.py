# -*- coding: utf-8 -*-
"""**界面判定回归集**（作者 2026-12-01 要求：今晚的真实界面帧全部入用例）。

每张图都是**实机原帧**（3840×2160），断言 `_screen_kind` 判到预期状态。
以后改判定逻辑，必须这一整套都通过 —— 否则就是"改一处、坏一处"。

为什么需要：今晚实测出现过 `login ↔ du_home` 来回抖
（登录页的「开始游戏」被 du_home 判据误命中），就是这个用例要防的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FIX = ROOT / "tests" / "fixtures" / "ui"

#: (文件名, 期望状态)
CASES = [
    ("item_desc__星琼说明.png", "item_desc"),
    ("station_select__选择下一站.png", "station_select"),
    ("supply_popup__列车补给.png", "supply_popup"),
    ("login__开始游戏.png", "login"),
    ("kicked__顶号弹窗.png", "kicked"),
    # ★ 2026-12-31（作者 A）：事件页拆状态 —— 正文/剧情页 → event_story；有 ❇ 选项/确定 → event_options
    ("event_panel__正文页.png", "event_story"),
    ("event_panel__到底出现选择.png", "event_story"),
    ("event_panel__选项页.png", "event_options"),
    ("event_panel__已选待确定.png", "event_options"),
    ("event_panel__后续剧情.png", "event_story"),
    ("reward_popup__面具升级.png", "reward_panel_OR_reward_popup"),
    ("reward_popup__获得物品.png", "reward_panel_OR_reward_popup"),
    ("in_run__事件在正面_标题牌1.png", "in_run"),
    ("pause__暂停面板.png", "pause"),
]


def _load(name: str):
    p = FIX / name
    if not p.is_file():
        pytest.skip(f"缺用例图 {name}")
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


def _kind(name: str) -> str:
    from sr_od.app.div_uni.m7a_port import runner

    frame = _load(name)
    return runner._screen_kind(frame)


@pytest.mark.parametrize("name,want", CASES)
def test_screen_kind_matches(name, want):
    got = _kind(name)
    if want == "reward_panel_OR_reward_popup":
        # 「获得物品」弹窗与「积分奖励」面板是两种界面，两者都算合法（都不能判 unknown）
        assert got in ("reward_popup", "reward_panel"), f"{name}: 判成 {got}"
        return
    assert got == want, f"{name}: 期望 {want}，实际 {got}"


def test_login_and_du_home_do_not_flip():
    """**今晚的抖动**：同一张登录页帧，连判 3 次必须是同一状态（不能 login/du_home 交替）。"""
    from sr_od.app.div_uni.m7a_port import runner

    frame = _load("login__开始游戏.png")
    got = [runner._screen_kind(frame.copy()) for _ in range(3)]
    assert len(set(got)) == 1, f"同一帧判定不稳定：{got}"
    assert got[0] == "login", f"登录页被判成 {got[0]}（应为 login）"
