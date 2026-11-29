"""按作者指令：**先闭环重置位置 → 自己走到左边那个事件前 → 按 F**。

这不是"再试一次"的脚本，而是一次**闭环取证运行**：
每一步都有可观测后置条件，失败就命名终态，不许把"走了一段"当成功。

流程
----
1. `_reset_position_closed()`：ESC → 暂离 → 开始游戏 → 继续进度，直到重新读到阶段行；
2. **扫描-接近循环**（最多 `--budget` 秒）：
   * 见到 F 且标签含「事件」 ⇒ 立刻 `F → S(0.2) → F`（M7A 原序），然后验证事件界面是否出现；
   * 没见到 F ⇒ 不冲刺走 0.8 秒；每走 2 步**向左转 15°**（左事件在入口左前方）；
   * 走不动（连续两次相位相关位移 < 阈值）⇒ 抖动换角度；
3. 终态命名：`success`（事件界面已打开）/ `exhausted`（预算用完）/ `blocked`（一直被挡）。

用法::

    python tools\\dbg\\go_press_event.py --budget 100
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


def main() -> int:
    ap = argparse.ArgumentParser(description="重置 → 走到左边事件 → 按 F")
    ap.add_argument("--budget", type=float, default=100.0, help="扫描-接近的预算秒数")
    ap.add_argument("--no-reset", action="store_true", help="跳过重置（调试用）")
    ap.add_argument("--turn-first", type=float, default=15.0, help="开局先向左转多少度")
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat import dbg as _dbg
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    def log(msg: str) -> None:
        print(f"  [{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    try:
        # ---------- ① 闭环重置 ----------
        if not args.no_reset:
            log("闭环重置位置")
            ok, detail = R._reset_position_closed(timeout=90)
            log(f"重置结果：{'成功' if ok else '失败'}  {detail}")
            if not ok:
                _dbg.receipt("reset", "reset_position_closed", "stage line visible", "blocked",
                             detail=str(detail)[:80])
                return 3
            _k = R._stage_key()
            log(f"重置后阶段：{_k}")

        # ---------- ② 先向左偏一点（左事件在入口左前方） ----------
        if args.turn_first:
            log(f"向左转 {args.turn_first:.0f}°")
            R._turn_camera(args.turn_first / 120.0)

        # ---------- ③ 直走接近（**只瞄一次，之后不转向**） ----------
        # ★ 2026-11-28 20:2x 血的教训：原来"每走两步再左转 15°"会累积转到 60°+，
        #   直接从入口斜着走到滨水护栏上，然后就一直"被挡"。正确做法是：
        #   **瞄一次 → 直走 → 每步查 F**，只有"被挡"时才允许微调。
        t0 = time.monotonic()
        walks = 0
        blocked = 0
        result = None
        max_walks = max(4, int(args.budget / 0.9))
        while time.monotonic() - t0 < args.budget and walks < max_walks:
            f = False
            label = ""
            try:
                f = bool(R._f_prompt_stable(tries=2))
                label = (R._prompt_label() or "") if f else ""
            except Exception:                 # noqa: BLE001
                pass

            if f and R._should_press_f(label):
                log(f"见到 F，标签={label!r} ⇒ 按 F（F → S0.2 → F）")
                R._press_f_series()
                time.sleep(1.8)
                opened = False
                try:
                    opened = bool(R._is_event_page() or R._event_choice_visible())
                except Exception:             # noqa: BLE001
                    opened = False
                _dbg.receipt("event", "press_f_series", "event page visible",
                             "success" if opened else "blocked", label=label)
                if opened:
                    log("✓ 事件界面已打开 ⇒ success")
                    result = "success"
                    break
                log("⚠ F 按了但没看到事件界面（继续直走）")
                blocked += 1
                if blocked >= 3:
                    result = "blocked"
                    break
                continue

            moved = R._walk_checked(0.7, sprint=False)
            walks += 1
            if moved is False:
                blocked += 1
                log(f"走不动（blocked={blocked}，walks={walks}）")
                if blocked >= 2:
                    # 只允许小角度微调（不累积大转向）
                    R._turn_camera(10.0 / 120.0)
                    blocked = 0
                try:
                    R._unstick_jiggle(tries=1)
                except Exception:             # noqa: BLE001
                    pass
            else:
                blocked = 0
            log(f"直走 {walks} 步  F={f}  阶段={R._stage_key()}")

        if result is None:
            result = "exhausted"
            log(f"预算 {args.budget:.0f}s 用完 ⇒ exhausted")
        _dbg.receipt("event", "scan_approach", "event page visible", result,
                     walks=walks, seconds=round(time.monotonic() - t0, 1))
        print(f"  终态：{result}")
        return 0 if result == "success" else 1
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("go_press_event 收尾")
        bridge.uninstall_bridge()


if __name__ == "__main__":
    raise SystemExit(main())
