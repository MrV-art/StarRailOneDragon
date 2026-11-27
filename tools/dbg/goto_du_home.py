"""把游戏导航到**差分宇宙主页**（模式选择屏），只导航、不进局、不打怪。

用途（2026-11-27 10:1x 作者要求）：开图鉴前先把界面推到差分宇宙主页；
后续看图鉴/说明页时也用它回到同一个起点。

用法::

    python tools\\dbg\\goto_du_home.py            # 导航并截图
    python tools\\dbg\\goto_du_home.py --no-nav   # 只截图（已经在主页时）

产物：``debug\\shots\\<时间>-du_home-clean.png``（正确颜色）。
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
OUT = PROJECT / "debug" / "shots"
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(description="导航到差分宇宙主页（模式选择屏）")
    ap.add_argument("--no-nav", action="store_true", help="只截图，不导航")
    ap.add_argument("--timeout", type=float, default=180.0, help="导航超时秒")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import entry

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口（先启动游戏）")
        return 2

    bridge.install_bridge(ctl)
    entry.install_entry_hook()
    ok = False
    try:
        print(f"  起始界面={screen.current_screen(refresh=True)!r} 局内={screen.is_in_run()}")
        if not args.no_nav:
            if not screen.is_in_run():
                print("  确保在大世界…")
                entry.ensure_in_world(timeout=90.0)
            print("  导航到差分宇宙主页（enter_run=False ⇒ 停在模式选择/续档屏）…")
            ok = entry.navigate_to_mode_select(timeout=args.timeout, enter_run=False)
            print(f"  导航结果：{ok!r}  界面={screen.current_screen(refresh=True)!r}")
        else:
            ok = True
    finally:
        OUT.mkdir(parents=True, exist_ok=True)
        try:
            rgb = ctl.get_screenshot()
            if rgb is not None:
                bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
                p = OUT / f"{time.strftime('%H%M%S')}-du_home-clean.png"
                cv2.imwrite(str(p), bgr)
                print(f"  截图：{p}")
        except Exception as exc:             # noqa: BLE001
            print(f"  ⚠ 截图失败：{type(exc).__name__}: {exc}")
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("goto_du_home 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
