# -*- coding: utf-8 -*-
"""**只读探针**：数事件，不动游戏。

作者 2026-11-30 要求：「你不是说是看数量吗」——之前的验证都是**全流程**跑
（会转视角、会按 W、会重置），拿它验证"计数"是错的。这个脚本：

  · 只做：抓帧 → 标题牌检测（M7A 抄来的）→ 模型候选检测 → 打印
  · **绝不**按键、转视角、点击、走位（一次 SendInput 都不发）
  · 支持 --loops/--interval 连续采样，观察标题牌是否会淡出

用法：
    python tools/dbg/count_probe.py                # 采一次
    python tools/dbg/count_probe.py --loops 10 --interval 3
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
    ap.add_argument("--loops", type=int, default=1, help="采样次数")
    ap.add_argument("--interval", type=float, default=3.0, help="采样间隔秒")
    ap.add_argument("--save", default="", help="保存最后一帧到该路径")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import cv2
    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    class _Shim:
        def __getattr__(self, name):
            return getattr(ctl, name)

    shim = _Shim()
    try:
        R._ensure_foreground()
        for i in range(args.loops):
            frame = R._frame_grab()
            titles = R._find_event_titles(bgr=frame)
            try:
                cands = R._interact_candidates(shim) or []
            except Exception as exc:                 # noqa: BLE001
                cands = []
                print(f"  模型检测异常 {type(exc).__name__}: {exc}")
            door = R._frame_door_box()
            print(f"[{i + 1}/{args.loops}] 阶段={R._stage_text()!r}")
            print(f"    标题牌 {len(titles)} 个 x={[int(t[0]) for t in titles]}")
            print(f"    模型事件候选 {len(cands)} 个 cx={[int((b[0][0] + b[1][0]) / 2) for b in cands]}")
            print(f"    门框={'有' if door else '无'}")
            if args.save and i == args.loops - 1:
                cv2.imwrite(args.save, frame)
                print(f"    已保存 {args.save}")
            if i + 1 < args.loops:
                time.sleep(args.interval)
    finally:
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    sys.exit(main())
