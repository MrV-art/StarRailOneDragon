# -*- coding: utf-8 -*-
# 排查实验（非单步）：这是**连续跑**入口（`_our_loop`），不是单步调试；
# 单步只允许 tools/dbg/step.py（runner.STEP_ENTRY）。
"""差分宇宙**连续跑**入口（与单步同一决策链：`_our_loop` → `flow_step_once`）。

作者 2026-12-11：「现在连续跑模式试一下」。

与单步的关系（`step_equivalence_gate` L1+L2 已保证）：
    单步 `tools/dbg/step.py`            →  runner.STEP_ENTRY() = _flow_step_once_raw()
    连续 `tools/dbg/run_continuous.py`  →  runner._our_loop()（内部逐步调 flow_step_once()）
两者**同一个决策函数**，所以单步调通 = 连续可跑（不是经验判断，是结构保证）。

用法：
    python tools/dbg/run_continuous.py --minutes 10
    python tools/dbg/run_continuous.py --minutes 10 --log .log/continuous.log
"""
from __future__ import annotations

import argparse
import os
import sys
import types

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)


def main() -> int:
    ap = argparse.ArgumentParser(description="差分宇宙连续跑（与单步同一决策链）")
    ap.add_argument("--minutes", type=float, default=10.0, help="时间预算（分钟）")
    ap.add_argument("--log", default="", help="日志文件（默认只打到控制台）")
    ap.add_argument("--no-enter", action="store_true", help="不自动进场（已经在局内时用）")
    # ★ 2026-12-14（C3）：一键回到旧路径（C1 之前的 clear_area + 旧战斗段），用于对照/回退。
    ap.add_argument("--legacy", action="store_true",
                    help="走旧路径（clear_area + 旧战斗段），默认走新决策链")
    args = ap.parse_args()

    if args.log:
        os.makedirs(os.path.dirname(os.path.abspath(args.log)) or ".", exist_ok=True)
        os.environ["SR_OD_M7A_LOG_FILE"] = os.path.abspath(args.log)

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import entry, runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("[连续] 找不到游戏窗口", flush=True)
        return 2
    bridge.install_bridge(ctl)
    entry.install_entry_hook()

    print("[连续] 起始界面=%r 局内=%r" % (screen.current_screen(refresh=True), screen.is_in_run()), flush=True)

    if args.legacy:
        # ★ 2026-12-14（C3）：`--legacy` = 整体走**旧路径**（`div_uni_auto.run()` +
        #   clear_area + 旧战斗段）。这里直接交回旧入口，而不是在半新半旧的链上跑。
        from sr_od.app.div_uni import div_uni_auto as DU

        print("[连续] --legacy ⇒ 旧路径（clear_area + 旧战斗段），预算 %.0f 分钟"
              % args.minutes, flush=True)
        try:
            DU.set_legacy_mode(True)
            return int(DU.run(max_areas=14, skip_entry=args.no_enter) or 0)
        finally:
            b = bridge.current_input()
            if b:
                b.release_all_keys("连续跑(legacy)收尾")
            print("[连续] 已释放所有按键（legacy）", flush=True)
            bridge.uninstall_bridge()

    if not runner.ensure_ready(ctl, enter_run=not args.no_enter):
        print("[连续] ensure_ready 失败（没进到局内）", flush=True)
        bridge.uninstall_bridge()
        return 3

    du = DivergentUniverse()
    du.process_re_enter = types.MethodType(runner._our_re_enter, du)
    du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
    du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
    try:
        print(f"[连续] 开始跑，预算 {args.minutes} 分钟，阶段={runner._stage_label()}", flush=True)
        ok = runner._our_loop(du, max_minutes=args.minutes)
        print(f"[连续] 结束 ok={ok} 阶段={runner._stage_label()}", flush=True)
        if ok is None:
            # ★ 2026-12-15：`_our_loop` 里一个裸 return 会让它返回 None（不是 True/False），
            #   以前只打 `ok=None` 就按失败退出 —— 连续跑 11 分钟后静默结束没人看出是 bug。
            #   见 docs/FMEA-主循环裸return.md。
            print("[连续] ⚠️ 主循环返回 None（不是 True/False）—— 检查 `_our_loop` 的 while 里"
                  "是不是有裸 return；闸门 ㊲「循环体内不许裸 return」会拦", flush=True)
            return 4
        return 0 if ok else 1
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("连续跑收尾")
        print("[连续] 已释放所有按键", flush=True)
        bridge.uninstall_bridge()


if __name__ == "__main__":
    raise SystemExit(main())
