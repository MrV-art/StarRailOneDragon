# 排查实验（非单步）：一个进程里连跑 N 步，用来观察计数是否按预期推进
# -*- coding: utf-8 -*-
"""预算探针：重置位置 → 在同一进程里连跑 N 步 `_flow_step_once_raw()`。

为什么不是单步：单步每步一个新进程，模型/OCR 每次冷启动 ~10 秒；
本工具只为**观察计数推进与盲走预算是否够用**，所以一个进程连跑（`--budget 12`）。

单步调试仍然只走 `tools/dbg/step.py`（`runner.STEP_ENTRY`），本文件属排查实验。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for p in (REPO, os.path.join(REPO, "src"), os.path.join(REPO, "src", "sr_od", "app", "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(REPO)


def main() -> int:
    ap = argparse.ArgumentParser(description="连跑 N 步（观察计数/预算）")
    ap.add_argument("n", nargs="?", type=int, default=12)
    ap.add_argument("--no-reset", action="store_true", help="跳过重置")
    args = ap.parse_args()

    from sr_od.app.div_uni.m7a_port import runner as R

    if not args.no_reset:
        print("[探针] 重置位置…", flush=True)
        t0 = time.time()
        ok, why = R._reset_position_closed(timeout=90.0)
        print(f"[探针] 重置={ok}（{why}）耗时 {time.time() - t0:.0f}s"
              f" | 阶段={R._stage_text()!r}", flush=True)

    for k in range(1, args.n + 1):
        t = time.time()
        try:
            out = R._flow_step_once_raw()
        except Exception as exc:                       # noqa: BLE001
            print(f"[{k:02d}] 异常 {type(exc).__name__}: {exc}", flush=True)
            break
        print(f"[{k:02d}] {time.time() - t:5.1f}s | {out}", flush=True)
        if R._screen_kind() in ("station_select", "station"):
            print("[探针] 出现选站点卡 ⇒ 本区已过，停止", flush=True)
            break
    print("[探针] 结束", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
