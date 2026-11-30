# -*- coding: utf-8 -*-
"""**步进模式**：只观察、不动作，把「甲 态 / 乙 见 / 丙 作」写进状态卡。

作者 2026-11-30：「脚本能不能加个步进的功能，把甲乙丙输出到卡片里给我看看，
这样我就能知道脚本现在是在做什么了」

它和正式流程用的是**同一套判定**（`_screen_kind` / `_find_event_titles` /
`event_templates.find_event_boxes` / `_NEXT_ACTION`），区别只有一条：
**不发任何按键、不点击**。默认每 2 秒刷一次卡，`--act` 才允许动作（默认关）。

用法：
    python tools/dbg/step_tick.py                 # 无限步进（Ctrl+C 停）
    python tools/dbg/step_tick.py --loops 20      # 20 步
    python tools/dbg/step_tick.py --interval 1.5
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loops", type=int, default=0, help="0=无限")
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import dbg
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    mapping = getattr(R, "_NEXT_ACTION", {})
    i = 0
    try:
        while args.loops <= 0 or i < args.loops:
            i += 1
            frame = R._frame_grab()
            if frame is None:
                dbg.set_view(kind="unknown", seen="抓帧失败", next_action="等待")
                print(f"  [{i}] 抓帧失败")
                time.sleep(args.interval)
                continue
            kind = R._screen_kind(frame)
            stage = ""
            try:
                stage = R._stage_text() or ""
            except Exception:                    # noqa: BLE001
                pass
            titles = R._find_event_titles(bgr=frame)
            boxes = ET.find_event_boxes(frame)
            yolo = 0
            try:
                yolo = len(R._interact_candidates(ctl) or [])
            except Exception:                    # noqa: BLE001
                pass
            seen = (f"阶段={stage or '无'}  标题牌={len(titles)}  画框={len(boxes)}  YOLO={yolo}")
            nxt = mapping.get(kind, "（未登记）")
            dbg.set_view(kind=kind, seen=seen, next_action=nxt)
            dbg.decide("step_tick", phase="observe")
            print(f"  甲 {kind} | 乙 {seen} | 丙 {nxt}", flush=True)
            time.sleep(max(0.5, args.interval))
    except KeyboardInterrupt:
        print("  已停止（Ctrl+C）")
    finally:
        dbg.set_view(kind="idle", seen="步进模式已停止", next_action="—")
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    sys.exit(main())
