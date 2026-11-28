"""闭环重置位置（调 `runner._reset_position_closed`）—— 只负责计时与报告。

与旧 `reset_position.py` / `reset_position2.py` 的区别
------------------------------------------------------
* 旧版：固定 `sleep(4)`/`sleep(7)` 推进 ⇒ 26~34 秒；且"点完就报成功"，实测有 5 秒假成功；
* 本工具：交给产品代码里的**闭环状态机** —— 每 0.18 秒认一次界面
  （in_run / pause / du_home / terminal / unknown），只做该做的那一个动作，
  下一步必须等到界面真的变化，最后必须重新读到阶段行。

用法::

    python tools\\dbg\\reset_position3.py
"""

from __future__ import annotations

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


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="闭环重置位置（带验证、按界面轮询）")
    ap.add_argument("--timeout", type=float, default=60.0)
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

    t0 = time.monotonic()
    try:
        print(f"  当前界面 = {R._screen_kind()}")
        ok, detail = R._reset_position_closed(timeout=args.timeout, want_stage=True)
        dt = time.monotonic() - t0
        print(f"  闭环重置：{'成功' if ok else '失败'}  用时 {dt:.1f}s  详情={detail!r}")
        print(f"  结束后界面 = {R._screen_kind()}，阶段行 = {R._ocr_line(R.RESET_CROP_STAGE)!r}")
        return 0 if ok else 1
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("reset_position3 收尾")
        bridge.uninstall_bridge()


if __name__ == "__main__":
    raise SystemExit(main())
