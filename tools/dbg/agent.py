# -*- coding: utf-8 -*-
"""**Agent 入口**（2026-12-15 作者）：给 Agent 用的「看一眼 / 进场 / 离场 / 结算」薄壳。

为什么有它（实机 22:58）：被顶下线弹窗 —— 脚本里**有**这套状态机
（`runner._screen_kind()=='kicked'` → `_reset_position_closed` 的 kicked 分支 →
`_reset_position_closed` 往返 = `runner.ensure_in_run()`），但
  · `ensure_in_run()` **没有生产调用方**（只有测试）；
  · `run_continuous` 入口走的是 `entry.navigate_to_mode_select()`，它用 OneDragon 的
    `screen.current_screen()`（对这个弹窗是 `unknown`）⇒ 连按 6 次 ESC。
Agent 只能自己写 python 调函数，每次都拼一遍 ctx/桥 —— 又慢又容易错。
所以做成**一条命令**，以后「Agent 能不能直接做」不再靠现场拼。

规矩（硬，闸门 `tests/test_agent_entry.py` 会查）：
  · 本文件**只调用既有唯一实现**（`ensure_ready` / `ensure_in_run` /
    `leave_to_world_via_zzz` / `settle_current_run` / `_screen_kind` …），
    **不写自己的判定、不写坐标、不发任何输入**；
  · 单步仍然只走 `tools/dbg/step.py`（`runner.STEP_ENTRY`）—— 本文件不含 step。

用法（Agent 可直接执行）：
    python tools/dbg/agent.py status [--shot]   # 看当前界面（可选存帧）
    python tools/dbg/agent.py enter             # 回到局内（含 kicked/login 恢复链）
    python tools/dbg/agent.py leave             # 回主世界（表驱动 exit，保留进度）
    python tools/dbg/agent.py settle            # 结束并结算（会结算掉这局！）
"""
from __future__ import annotations

import argparse
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)


def _prepare():
    """建 controller + 装桥（与 run_continuous 同一套）。返回 (ctl, bridge)。"""
    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import entry

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        raise SystemExit("找不到游戏窗口")
    bridge.install_bridge(ctl)
    entry.install_entry_hook()
    return ctl, bridge


def _finish(bridge) -> None:
    """收尾：释放按键 + 卸桥（和 run_continuous 一样，防「角色自己在走」）。"""
    try:
        b = bridge.current_input()
        if b:
            b.release_all_keys("agent.py 收尾")
    except Exception:  # noqa: BLE001
        pass
    try:
        bridge.uninstall_bridge()
    except Exception:  # noqa: BLE001
        pass


def cmd_status(shot: bool = False) -> int:
    """看一眼当前界面（只读）。"""
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    print("screen_kind = %r" % R._screen_kind(), flush=True)
    print("ui_flow_state = %r" % F.detect_state(), flush=True)
    print("stage = %r" % R._stage_label(), flush=True)
    print("in_run = %r" % bool(screen.is_in_run()), flush=True)
    if shot:
        import cv2

        img = R._frame_grab()
        if img is not None:
            os.makedirs(os.path.join(REPO, "debug", "shots"), exist_ok=True)
            out = os.path.join(REPO, "debug", "shots", "agent_%s.png" % time.strftime("%H%M%S"))
            cv2.imwrite(out, img)
            print("shot = %s (%dx%d)" % (out, img.shape[1], img.shape[0]), flush=True)
    return 0


def cmd_enter() -> int:
    """回到局内：ensure_ready（kicked/login 会先走 ensure_in_run 恢复链）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl, bridge = _prepare()
    try:
        ok = R.ensure_ready(ctl, enter_run=True)
        print("ensure_ready = %r" % ok, flush=True)
        return 0 if ok else 1
    finally:
        _finish(bridge)


def cmd_leave() -> int:
    """回主世界（表驱动 EXIT，保留本局进度）。"""
    from sr_od.app.div_uni.m7a_port import entry

    _, bridge = _prepare()
    try:
        ok, detail = entry.leave_to_world_via_zzz(timeout=60.0)
        print("leave_to_world = %r %r" % (ok, detail), flush=True)
        return 0 if ok else 1
    finally:
        _finish(bridge)


def cmd_settle() -> int:
    """结束并结算当前这局（**会结算掉**！只在明确要重开一局时用）。"""
    from sr_od.app.div_uni.m7a_port import entry

    _, bridge = _prepare()
    try:
        ok = entry.settle_current_run(timeout=120.0)
        print("settle_current_run = %r" % ok, flush=True)
        return 0 if ok else 1
    finally:
        _finish(bridge)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Agent 入口：status / enter / leave / settle")
    sub = ap.add_subparsers(dest="cmd")
    p_st = sub.add_parser("status", help="看当前界面（只读）")
    p_st.add_argument("--shot", action="store_true", help="同时存一帧到 debug/shots/")
    sub.add_parser("enter", help="回到局内（含被顶下线/登录页恢复链）")
    sub.add_parser("leave", help="回主世界（保留进度）")
    sub.add_parser("settle", help="结束并结算（会结算掉这局）")
    args = ap.parse_args(argv)
    if args.cmd == "status":
        if args.shot:
            _, bridge = _prepare()
            try:
                return cmd_status(shot=True)
            finally:
                _finish(bridge)
        return cmd_status(shot=False)
    if args.cmd == "enter":
        return cmd_enter()
    if args.cmd == "leave":
        return cmd_leave()
    if args.cmd == "settle":
        return cmd_settle()
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
