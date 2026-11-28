"""**对准门再走**的决定性实验：验证"走不到门"到底是"被挡"还是"朝向错"。

为什么需要它
------------
2026-11-28 我两次把"接近门候选 20 秒未成功"判为**被挡**，作者质疑：
「首领区域，初始位置和门之间除了首领没有别的东西，首领都死了，怎么可能挡住」。

这个质疑很可能对：`_approach_door_checked` 里用的是 `_door_box(self) or box`，
而 `_door_box` 在多个实测帧上返回 **None** ⇒ 不转向 ⇒ `_walk` 沿**当前朝向**盲走。
于是"走不到门"其实是"朝错方向走"，不是被挡。

本脚本做严格对照：每一步都
1. 用**统一判据** `_any_door_box` 找门；
2. 把门转向画面中央（偏差 → 转）；
3. 走一小步，用**相位相关**量出头是否真的平移、往哪个方向；
4. 打印门框尺寸（距离代理）+ F 提示 + 标签。

判据：
* 门宽逐轮**变大** ⇒ 在接近（说明没被挡）；
* 位移量 ≈ 0 且门宽不变 ⇒ 真的被挡；
* 门宽不增反减 ⇒ 朝向/方向错。

用法::

    python tools\\dbg\\guided_door.py --steps 40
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
STAGE_CROP = (0.0, 0.0, 0.30, 0.07)


def main() -> int:
    ap = argparse.ArgumentParser(description="对准门再走：诊断被挡 vs 朝向错")
    ap.add_argument("--steps", type=int, default=40)
    ap.add_argument("--walk", type=float, default=0.45)
    ap.add_argument("--press-f", action="store_true", help="出现「随意门」标签时真的按 F")
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    class _D:
        def detect_events(self):
            return []

    d = _D()

    def stage() -> str:
        try:
            auto.take_screenshot()
            return (auto.get_single_line_text(crop=STAGE_CROP, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    stage0 = stage()
    print(f"  起始阶段 = {stage0!r}")
    wider = 0
    prev_w = None
    hit_f = False
    try:
        for i in range(args.steps):
            auto.take_screenshot()
            box = R._any_door_box(d)
            w = R._door_width(box)
            f_ok = R._f_prompt()
            lab = R._prompt_label() if f_ok else ""
            print(f"  [{i + 1:02d}] 门框={box} 宽={w}px  F={f_ok} 标签={lab!r}")
            if f_ok and R._is_random_door_label(lab):
                hit_f = True
                print("  ✓ 出现「随意门」标签（与 M7A 录像一致，门宽门槛 ~200-250px）")
                if args.press_f:
                    ok = R._press_f_series(R._stage_key())
                    print(f"  按 F 结果 = {ok}；阶段 = {stage()!r}")
                break
            before = R._frame_grab()
            if box is not None:
                R._turn_to_door(d, box, max_steps=2)
            moved = R._walk_checked(args.walk, sprint=True)
            after = R._frame_grab()
            dx, dy, resp = R._frame_shift(before, after)
            if prev_w is not None:
                if w > prev_w + 5:
                    wider += 1
            prev_w = w
            print(f"       走动={moved} 位移 dx={dx:.1f} dy={dy:.1f} resp={resp:.2f}")
            if stage() != stage0 and stage():
                print(f"  阶段已变化 → {stage()!r}")
                break
    finally:
        try:
            _from = None
            auto.press_key_up("w")
            auto.press_key_up("shift")
        except Exception:                    # noqa: BLE001
            pass
        b = bridge.current_input()
        if b:
            b.release_all_keys("guided_door 收尾")
        bridge.uninstall_bridge()

    print(f"\n  小结：门宽变大次数={wider}  最终阶段={stage()!r}  见到随意门={hit_f}")
    return 0 if hit_f else 1


if __name__ == "__main__":
    raise SystemExit(main())
