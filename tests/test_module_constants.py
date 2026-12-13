# -*- coding: utf-8 -*-
"""护栏：关键模块级常量**不许被误删**（2026-12-13 两次事故的机械防线）。

事故记录：
  · 2026-12-11 runner.py：用「按行号替换函数体」时，把紧随其后的
    `BLOCKED_EVENT_OPTION_UNCONFIRMABLE` / `BLOCKED_EVENT_DIALOG_TIMEOUT` /
    `EV_OPTION_TRIES` / `EV_DIALOG_SECONDS` 一起删掉；
  · 2026-12-13 div_uni_auto.py：替换 `pick_station()` 时删掉 `IN_RUN_STATES` / `LOBBY_HINTS`，
    导致一条龙进场即 `NameError`（rc=9）。

  ⇒ 这类错误编译期发现不了（同模块别处仍在"引用"这些名字），只有运行时才炸。
     所以用"清单 + 断言"钉住：常量定义没了 ⇒ 测试直接红。

维护：新增这类"被多处引用的模块级常量"时，往 REQUIRED 里加一行。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src"

#: (文件相对路径, 常量名, 为什么不能丢)
REQUIRED = [
    ("sr_od/app/div_uni/div_uni_auto.py", "IN_RUN_STATES", "is_in_run 判据；丢了就 NameError"),
    ("sr_od/app/div_uni/div_uni_auto.py", "LOBBY_HINTS", "is_in_run 判据；丢了进场即崩"),
    ("sr_od/app/div_uni/div_uni_auto.py", "BATTLE_WORDS", "旧战斗判据的回退路径"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "BLOCKED_EVENT_OPTION_UNCONFIRMABLE",
     "事件确认失败终态；丢了失败会静默"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "BLOCKED_EVENT_DIALOG_TIMEOUT", "事件超时终态"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "EV_OPTION_TRIES", "_event_option_pick 默认参数"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "EV_DIALOG_SECONDS", "事件整页超时"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "BATTLE_CUES", "战斗判据表（cues.py 用法）"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "BATTLE_HUD_ANCHOR", "战斗 HUD 右下锚点"),
    ("sr_od/app/div_uni/m7a_compat/screen.py", "IN_RUN_LINE_CROP", "阶段行裁剪带（读全字的宽度）"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "STATION_KEYWORDS", "区域名白名单"),
    ("sr_od/app/div_uni/m7a_port/runner.py", "STEP_ENTRY", "单步唯一入口"),
    ("sr_od/app/div_uni/m7a_port/station_policy.py", "STATION_PRIORITY", "站点优先级表"),
    ("sr_od/app/div_uni/m7a_port/station_policy.py", "FIXED_STATIONS", "首领/休整固定站点"),
    ("sr_od/app/div_uni/div_uni_auto.py", "GUIDE_PLANET_XY",
     "legacy 进场星球坐标（必须=entry.GUIDE_PLANET_STD×2，2026-12-13 订正过）"),
]


@pytest.mark.parametrize("relpath,name,why", REQUIRED, ids=[r[1] for r in REQUIRED])
def test_module_constant_defined(relpath, name, why):
    """常量必须在**模块顶层**有赋值，而不只是被引用。"""
    src = (SRC / relpath).read_text(encoding="utf-8")
    assert f"\n{name} =" in src or f"\n{name}:" in src, (
        f"{relpath} 里 `{name}` 没有模块级定义了（{why}）")
