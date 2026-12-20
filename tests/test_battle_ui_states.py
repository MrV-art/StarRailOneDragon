# -*- coding: utf-8 -*-
"""战斗右上角开关状态（2026-12-20 作者实机素材）：自动/二倍速 的 on/off/slashed，**跨背景**。

真值=人眼过 zoom sheet（debug/shots/auto_icons_zoom.png、speed_icons_all.png）。
  · 自动：13 张战斗帧全为「金黄 + 星」= on；6 张作者双关帧 = off；4 张非战斗帧 = unknown
  · 二倍速：4 张 on（0025/0320/0999/1086 亮白+星）、9 张 slashed（灰+斜杠）、6 张 off、4 张 unknown
  · 金黄落叶背景（battle_area_6_13_4k.jpg）不得误判 on（星标判据必须先过字形存在闸门）
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

FR = _ROOT / "tests" / "data" / "auto_battle" / "frames"
OFF = _ROOT / "tests" / "data" / "battle_ui"
SPEED_ON = {"0025_002335", "0320_165340", "0999_102359", "1086_105004"}
DARK4 = ("0001_001315", "0149_142111", "0282_164430", "0449_205716")

NEWBG_OFF = (("off_newbg_00.jpg", "newbg_00"), ("off_newbg_01.jpg", "newbg_01"), ("off_newbg_02.jpg", "newbg_02"))


def _ui():
    from sr_od.app.div_uni.m7a_port import battle_ui

    return battle_ui


def _read(p):
    img = cv2.imdecode(__import__("numpy").fromfile(str(p), dtype="uint8"), cv2.IMREAD_COLOR)
    assert img is not None, str(p)
    return img


def _battle_frames():
    return sorted(p for p in FR.iterdir() if p.suffix in (".jpg", ".png"))


def test_auto_on_all_battle_frames():
    ui = _ui()
    n = 0
    for p in _battle_frames():
        if p.stem in DARK4:
            continue
        st, sc = ui.auto_battle_state(_read(p))
        assert st == "on", (p.name, st, sc)
        n += 1
    assert n == 13, n


def test_auto_off_on_author_capture():
    ui = _ui()
    for i in range(6):
        st, sc = ui.auto_battle_state(_read(OFF / ("off_%02d.jpg" % i)))
        assert st == "off", (i, st, sc)


def test_speed_states():
    ui = _ui()
    for p in _battle_frames():
        if p.stem in DARK4:
            continue
        st, sc = ui.speed_state(_read(p))
        want = "on" if p.stem in SPEED_ON else "slashed"
        assert st == want, (p.name, st, sc)
    for i in range(6):
        st, sc = ui.speed_state(_read(OFF / ("off_%02d.jpg" % i)))
        assert st == "off", (i, st, sc)


def test_dark_frames_are_unknown():
    ui = _ui()
    for p in _battle_frames():
        if p.stem in DARK4:
            assert ui.auto_battle_state(_read(p))[0] == "unknown", p.name
            assert ui.speed_state(_read(p))[0] == "unknown", p.name


@pytest.mark.parametrize("name", ["battle_area_6_13_4k.jpg", "battle_area_strip_4k.jpg",
                                   "20261210-150926_choice_bless.jpg", "20261209-235936_pause.jpg"])
def test_no_false_positive_on_golden_leaves(name):
    ui = _ui()
    img = _read(_ROOT / "tests" / "data" / name)
    assert ui.auto_battle_state(img)[0] == "unknown", name
    assert ui.speed_state(img)[0] == "unknown", name


def test_new_background_snow_auto_and_speed_off():
    """★ 2026-12-20 作者第二背景（雪地/亮灰，双关 3 帧）：自动 off + 二倍速 off。
    亮背景上白图标有光晕 —— IoU 会掉到 0.64~0.83 ⇒ 判据改用高通墨水强度 + NCC。"""
    ui = _ui()
    for fn, _tag in NEWBG_OFF:
        img = _read(OFF / fn)
        assert ui.auto_battle_state(img)[0] == "off", fn
        st, sc = ui.speed_state(img)
        assert st == "off", (fn, st, sc)

def test_red_background_boss_new_off_frames():
    """★ 2026-12-20 14:19 第三背景（红色 boss 战，双关 3 帧）：自动 off + 二倍速 off。"""
    ui = _ui()
    for i in range(3):
        img = _read(OFF / ("off_redbg_%02d.jpg" % i))
        assert ui.auto_battle_state(img)[0] == "off", i
        assert ui.speed_state(img)[0] == "off", i

def test_red_background_on_frames_from_author_click():
    """作者 2026-12-20 14:27/14:29「点一下截图然后马上取消」：红背景黄色 on 两帧（自动 / 二倍速）。"""
    ui = _ui()
    a = _read(OFF / "on_redbg_00.jpg")
    assert ui.auto_battle_state(a) == ("on", 1.0)
    assert ui.speed_state(a)[0] == "off"
    s = _read(OFF / "speed_on_redbg_00.jpg")
    assert ui.auto_battle_state(s)[0] == "off"
    assert ui.speed_state(s) == ("on", 1.0)

def test_action_animation_frame_auto_and_speed_off():
    """2026-12-20 15:01 战斗中·我方行动中动画帧（HUD 可见、敌人暂不在场）：自动/二倍速都 off。"""
    import numpy as np

    ui = _ui()
    img = cv2.imdecode(np.fromfile(str(_ROOT / "tests" / "data" / "battle_ui" / "anim_1501.jpg"), dtype=np.uint8),
                          cv2.IMREAD_COLOR)
    st, sc = ui.auto_battle_state(img)
    assert st == "off", (st, sc)
    st, sc = ui.speed_state(img)
    assert st == "off", (st, sc)
