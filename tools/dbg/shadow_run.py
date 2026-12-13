# -*- coding: utf-8 -*-
"""影子对照专用跑法：旧主循环跑 **1 个区域**，同时记录新决策链的影子决策。

作者 2026-12-13："我现在不在玩，你可以开游戏" —— 授权开游戏做影子对照。
范围限定：`run(max_areas=1)`，避免长时间占用游戏。

用法：
    $env:USE_FLOW_SHADOW=1
    python tools/dbg/shadow_run.py            # 默认 1 个区域
    python tools/dbg/shadow_run.py 2          # 2 个区域
"""
from __future__ import annotations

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
    areas = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    os.environ.setdefault("USE_FLOW_SHADOW", "1")
    import div_uni_auto as DU

    print(f"[影子跑] 区域数={areas}｜USE_FLOW_SHADOW={os.environ.get('USE_FLOW_SHADOW')}", flush=True)
    print(f"[影子跑] 开始 {time.strftime('%H:%M:%S')}", flush=True)
    try:
        DU.release_all_keys("shadow_run 启动前清理")
    except Exception:                      # noqa: BLE001
        pass
    rc = 0
    try:
        rc = DU.run(max_areas=areas)
    except Exception:                      # noqa: BLE001
        import traceback

        traceback.print_exc()
        rc = 9
    finally:
        try:
            DU.release_all_keys("shadow_run 结束")
        except Exception:                  # noqa: BLE001
            pass
    print(f"[影子跑] 结束 rc={rc} {time.strftime('%H:%M:%S')}", flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
