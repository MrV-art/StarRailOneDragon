# -*- coding: utf-8 -*-
"""headless `tools/run_daily.py` 也要执行「结束后」设置（2026-12-29 作者 A）。

事故：`config/one_dragon.yml` 里 `after_done: 关闭游戏`，但每天自动化走的是无头
`tools/run_daily.py` —— 它以前不读 after_done（只有 GUI 的 OneDragonRunInterface 与
`SrOneDragonApp.__debug()` 会读）⇒ 一条龙跑完游戏不关（12-29 04:06 起的 StarRail.exe 到 07:30 还开着）。
修：run_daily 收尾按 after_done 执行：关闭游戏 → `ctx.controller.close_game()`；
关机 → `cmd_utils.shutdown_sys(60)`（与 GUI 对齐）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_run_daily_applies_after_done():
    src = (ROOT / "tools" / "run_daily.py").read_text(encoding="utf-8")
    assert "AfterDoneOpEnum" in src, "run_daily 必须读 AfterDoneOpEnum"
    assert "one_dragon_config.after_done" in src
    assert "ctx.controller.close_game()" in src, "关闭游戏要调 controller.close_game()"
    assert "shutdown_sys(60)" in src, "关机与 GUI 对齐（shutdown_sys(60)）"
    i_after = src.index("AfterDoneOpEnum")
    i_ret = src.index("return 0 if ok else 1")
    assert i_after < i_ret, "after_done 要在 return 之前执行"


def test_gui_after_done_reference_still_same():
    """对齐基准：GUI 里 after_done 的两种动作（防止以后改了一边）。"""
    src = (ROOT / "src" / "one_dragon_qt" / "view" / "one_dragon" / "one_dragon_run_interface.py"
           ).read_text(encoding="utf-8")
    assert "cmd_utils.shutdown_sys(60)" in src and "ctx.controller.close_game()" in src
