# -*- coding: utf-8 -*-
"""S2 实机验证：**连续跑（`_our_loop`）走单步决策链**是否正常（作者 2026-12-01 批准）。

目的（只验证一件事）：
    `_our_loop` 每轮先调 `flow_step_once()`（唯一实现 S1），旧大块处理器只作回退。
    要确认：连续跑时单步分支**真的在选、真的在动**，而不是一直落回退。

做法：
    · 关掉 `ensure_entry`（`-entry`），因为它会自己导航一遍，与当前所处界面（差分宇宙大厅）不符；
      本脚本自带"从大厅进局"的最小导航：点「开始游戏」→ 需要时点「继续进度」。
    · 主循环**限时**（默认 180 秒），到点由 `max_minutes` 自然退出；不杀进程、不强删。
    · 全程写日志到 `debug/s2_loop.log`，由调用方轮询。

用法：
    python tools/dbg/s2_loop_validate.py [--minutes 3]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

LOG = ROOT / "debug" / "s2_loop.log"


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                              # noqa: BLE001
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=3.0, help="主循环限时（分钟）")
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    LOG.parent.mkdir(parents=True, exist_ok=True)
    fh = open(LOG, "w", encoding="utf-8", buffering=1)

    def say(msg: str) -> None:
        print(msg, flush=True)
        fh.write(msg + "\n")

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)
    try:
        R._ensure_foreground()
        k0 = R._screen_kind()
        say(f"  起始界面={k0} 阶段={R._stage_text()!r}")

        # ① 从"差分宇宙大厅"进局：点「开始游戏」，出现「继续进度」就点它
        if k0 == "du_home":
            rows = R._ocr_frame_norm()
            tgt = next(((rx, ry) for (t, rx, ry) in rows if "开始游戏" in (t or "")), None)
            say(f"  「开始游戏」命中={tgt}")
            if tgt:
                R._send_click_norm(tgt[0], tgt[1])
                time.sleep(4)
            for _ in range(6):
                k = R._screen_kind()
                say(f"  进局中：界面={k}")
                if k == "in_run":
                    break
                rows = R._ocr_frame_norm()
                tgt2 = next(((rx, ry) for (t, rx, ry) in rows
                             if ("继续进度" in (t or "")) or ("开始游戏" in (t or ""))), None)
                if tgt2:
                    say(f"  点 {tgt2}")
                    R._send_click_norm(tgt2[0], tgt2[1])
                    time.sleep(4)
                else:
                    time.sleep(2)

        k1 = R._screen_kind()
        say(f"  进局后界面={k1} 阶段={R._stage_text()!r}")

        # ①b **入口导航**（作者裁定 A）：`_our_loop` 的前置假设是"已在差分宇宙界面"，
        #     它自己不会从大世界导航过去 —— 那是 `entry.navigate_to_mode_select()` 的职责。
        #     实测（22:39）：不导航时主循环停在 MAIN_WORLD/IDLE，"看不到阶段行（界面='main'，静默 20 轮）"。
        if R._screen_kind() not in ("in_run", "du_home"):
            from sr_od.app.div_uni.m7a_port import entry as _entry
            say("  调用 entry.navigate_to_mode_select() 进入差分宇宙…")
            ok_nav = _entry.navigate_to_mode_select()
            say(f"  入口导航={ok_nav} 现在界面={R._screen_kind()} 阶段={R._stage_text()!r}")

        # ② 跑主循环（限时）——这是 S2 的关键：观察它是否真的走单步分支
        du = R.DivergentUniverse()
        import types
        du.process_re_enter = types.MethodType(R._our_re_enter, du)
        du.process_battle_stage = types.MethodType(R._our_battle_stage, du)
        say(f"  进入 _our_loop（限时 {args.minutes} 分钟）…")
        t0 = time.time()
        # `_our_loop` 是**模块级函数**（`def _our_loop(self, ...)`），不是类方法
        ok = R._our_loop(du, max_minutes=args.minutes)
        say(f"  主循环结束 ok={ok} 用时={time.time()-t0:.1f}s")
        say(f"  结束界面={R._screen_kind()} 阶段={R._stage_text()!r}")
        return 0
    finally:
        try:
            bridge.uninstall_bridge()
        except Exception:                              # noqa: BLE001
            pass
        fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
