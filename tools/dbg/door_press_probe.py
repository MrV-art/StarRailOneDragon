"""门口按 F 的取证版：重置 → 走到提示 → **停稳 → 确认提示 → 按 F → 截图**。

作者 2026-11-28 19:3x：「不可能（门按 F 没反应）…你重置位置再来一次，最后停着不动就截图给我看看」。

所以本脚本不做任何自动重试/判定，只负责**按最"干净"的方式按一次 F**，并把每一步都截图留证：
  1. 闭环重置（回到区域入口）；
  2. 直走，直到出现 F 提示且标签含「随意门」；
  3. **松开 W 停稳 0.6 秒**，再确认一次提示还在（避免"移动中按无效"）；
  4. 只按一次 F；
  5. 分别在 按前 / 按后 1.0s / 按后 2.5s 截图，并读阶段行。

用法::

    python tools\\dbg\\door_press_probe.py --walk 14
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
    ap = argparse.ArgumentParser(description="门口按 F 取证")
    ap.add_argument("--walk", type=float, default=14.0)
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

    def shot(tag: str):
        auto.take_screenshot()
        bgr = np.asarray(auto.screenshot).copy()
        p = OUT / f"doorpress_{tag}.png"
        cv2.imwrite(str(p), bgr)
        return p

    try:
        print("  ① 闭环重置")
        ok, detail = R._reset_position_closed(timeout=90.0)
        print(f"     结果={'成功' if ok else '失败'} {detail!r}")
        k0 = R._stage_key()
        print(f"     阶段={k0!r}")
        shot("00_after_reset")

        print(f"  ② 直走（最多 {args.walk:.0f}s），找 F 提示")
        auto.press_key_down("w")
        auto.press_key_down("shift")
        found = False
        t0 = time.monotonic()
        try:
            while time.monotonic() - t0 < args.walk:
                time.sleep(0.2)
                if R._f_prompt():
                    lab = R._prompt_label() or ""
                    if R._is_random_door_label(lab):
                        found = True
                        print(f"     第 {time.monotonic() - t0:.1f}s 出现 F「{lab}」")
                        break
        finally:
            auto.press_key_up("w")
            auto.press_key_up("shift")

        if not found:
            print(f"  ✗ {args.walk:.0f} 秒内没走到「随意门」提示，结束")
            shot("99_no_prompt")
            return 1

        # ③ 停稳 0.6 秒后再确认提示（区分"移动中按无效"）
        time.sleep(0.6)
        still = R._f_prompt()
        lab2 = R._prompt_label() if still else ""
        print(f"     停稳后：F提示={still} 标签={lab2!r}")
        box = None
        try:
            box = R._find_door_by_eyes()
        except Exception:                    # noqa: BLE001
            box = None
        print(f"     门框={box} 宽={R._door_width(box)}px")
        p_before = shot("01_at_prompt_before_press")

        # ④ 只按一次 F，然后连拍
        print("  ③ 按 F（只按一次）")
        auto.press_key("f")
        time.sleep(1.0)
        k1 = R._stage_key()
        p1 = shot("02_after_press_1s")
        print(f"     1.0s 后：阶段={k1!r}  F提示={R._f_prompt()}  截图={p1.name}")
        time.sleep(1.5)
        k2 = R._stage_key()
        p2 = shot("03_after_press_2.5s")
        print(f"     2.5s 后：阶段={k2!r}  F提示={R._f_prompt()}  截图={p2.name}")

        changed = k0 is not None and k2 != k0
        print(f"  结论：{'阶段变化 ⇒ 按 F 生效' if changed else '阶段未变 ⇒ 按 F 没生效'}（{k0!r} → {k2!r}）")
        print(f"  取证图：{p_before.name} / {p1.name} / {p2.name}")
        return 0 if changed else 1
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("door_press_probe 收尾")
        bridge.uninstall_bridge()


if __name__ == "__main__":
    raise SystemExit(main())
