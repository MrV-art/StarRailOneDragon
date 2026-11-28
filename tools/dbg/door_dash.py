"""决定性实验：**战术退出 → 直走 → 见「随意门」就按 F**（作者 2026-11-28 19:2x 之后定案）。

为什么是这个脚本
----------------
`reset_pos_probe` 的实验把两件事同时定案了：
1. **暂离 + 继续进度确实会重置位置**（不移动时重置前后画面几乎一致；
   走到门口再暂离，会回到广场入口）；
2. 从这个入口**直走约 4 秒就贴到随意门**，`[F] → 随意门` 提示随之出现（门宽 503px）。

所以过区根本不需要"找门"：战术退出 → 直走 → 见提示就按。

闭环约束（照 skill `closed-loop-workflow`）
-------------------------------------------
* 按 F 前**必须**读标签且含「随意门」（不是见 F 就按；马桶/游戏机/调试台一律不按）；
* 成功判据是**阶段键变化**（按过 F 不算）；
* 按 F 有 1.5 秒冷却（作者要求：不要高频按 F）；
* 走不动就抖动脱困一次，不硬顶。

用法::

    python tools\\dbg\\door_dash.py                # 用当前站位直接试
    python tools\\dbg\\door_dash.py --reset        # 先闭环重置（回到入口）再试
    python tools\\dbg\\door_dash.py --reset --walk 12
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))
OUT = PROJECT / "debug" / "shots"


def main() -> int:
    ap = argparse.ArgumentParser(description="战术退出 → 直走 → 见随意门就按 F")
    ap.add_argument("--reset", action="store_true", help="先闭环重置（回到区域入口）")
    ap.add_argument("--walk", type=float, default=12.0, help="最多直走几秒")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    k0 = None
    try:
        if args.reset:
            print("  ① 闭环重置（战术退出 → 回区域入口）")
            ok, detail = R._reset_position_closed(timeout=90.0)
            print(f"     结果={'成功' if ok else '失败'}  {detail!r}")
            time.sleep(1.0)
        k0 = R._stage_key()
        print(f"  ② 开始直走（最多 {args.walk:.0f} 秒），期间每 0.2s 查 F 提示；阶段={k0!r}")

        pressed = 0
        last_press = 0.0
        shots = []
        auto.press_key_down("w")
        auto.press_key_down("shift")
        t0 = time.monotonic()
        blocked = 0
        try:
            while time.monotonic() - t0 < args.walk:
                time.sleep(0.2)
                if R._f_prompt():
                    lab = R._prompt_label() or ""
                    if R._is_random_door_label(lab):
                        auto.press_key_up("w")
                        auto.press_key_up("shift")
                        print(f"     第 {time.monotonic() - t0:.1f}s 出现 F「{lab}」⇒ 按 F")
                        if time.monotonic() - last_press > 1.5:
                            R._press_f_series(k0)
                            pressed += 1
                            last_press = time.monotonic()
                        time.sleep(0.8)
                        k1 = R._stage_key()
                        auto.take_screenshot()
                        shots.append(np.asarray(auto.screenshot).copy())
                        if k0 is not None and k1 != k0:
                            print(f"  ✓ 阶段变化：{k0!r} → {k1!r} ⇒ 已过区（按 F 共 {pressed} 次）")
                            break
                        auto.press_key_down("w")
                        auto.press_key_down("shift")
                    else:
                        # 不是随意门：不按，侧移一次避开（闭环：侧移后不再假装成功）
                        print(f"     第 {time.monotonic() - t0:.1f}s F「{lab or '(无标签)'}」不是随意门 ⇒ 不按，侧移避开")
                        if not R._strafe_checked("d", 0.5):
                            blocked += 1
            else:
                print(f"  直走 {args.walk:.0f} 秒结束，未过区（按 F {pressed} 次，被挡 {blocked} 次）")
        finally:
            auto.press_key_up("w")
            auto.press_key_up("shift")

        k2 = R._stage_key()
        if k0 is not None and k2 != k0:
            print(f"  最终：阶段 {k0!r} → {k2!r} ✓")
            return 0
        print(f"  最终：阶段仍是 {k2!r} ✗")
        auto.take_screenshot()
        p = OUT / "door_dash_end.png"
        cv2.imwrite(str(p), np.asarray(auto.screenshot))
        print(f"  结束帧 → {p}")
        return 1
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("door_dash 收尾")
        bridge.uninstall_bridge()


if __name__ == "__main__":
    raise SystemExit(main())
