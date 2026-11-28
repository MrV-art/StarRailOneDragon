"""ASU 走位引擎的**只读探针**：在真实画面上跑 `find_portal` / `get_now_area`，不发任何输入。

用途
----
移植了 ASU 的 `diver` 之后，第一步不是让它跑，而是先确认：
**它在我们 1920×1080 的画面里，到底能不能认出区域/界面。**
这个脚本只调"识别类"方法，**不调** `aim_portal` / `forward_until` / `press`。

第 8 个接缝（本脚本体现）
------------------------
ASU 的 `UniverseUtils.__init__` 假定窗口是 1920×1080；我们的进程 DPI 感知后
`GetClientRect` 返回 3840×2160 ⇒ 它内部的裁剪坐标会错。所以实例化后**强制**：

    d.xx, d.yy = 1920, 1080
    d.x0, d.y0 = 0, 0
    d.scx, d.scy = 1.0, 1.0

用法::

    python tools\\dbg\\asud_probe.py            # 采一帧，识别并画框
    python tools\\dbg\\asud_probe.py --frames 3 # 连采 3 帧看稳定性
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
    ap = argparse.ArgumentParser(description="ASU 走位引擎只读探针")
    ap.add_argument("--frames", type=int, default=1)
    ap.add_argument("--interval", type=float, default=1.2)
    args = ap.parse_args()

    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port.asud import diver as ad

    class Probe(ad.DivergentUniverse):
        """把会写盘/联网的初始化动作改成空操作（只保留识别能力）。"""

        def update_count(self, read=True):     # 不写 logs/notif.txt
            self.count = 0
            self.my_cnt = 0

        def notif(self, *a, **kw):             # 不发通知
            return 0

    print("  实例化 ASU DivergentUniverse（只读探针）…")
    t0 = time.monotonic()
    d = Probe(debug=1)
    print(f"  实例化完成，用时 {time.monotonic() - t0:.1f}s")

    # ★ 第 8 个接缝：强制内部尺寸 = 1920×1080（我们的画面就是这个尺寸）
    d.xx, d.yy = 1920, 1080
    d.x0, d.y0 = 0, 0
    d.scx, d.scy = 1.0, 1.0
    d.bx, d.by = 1920, 1080
    print(f"  内部尺寸已强制：xx={d.xx} yy={d.yy} scx={d.scx} scale={getattr(d, 'scale', '?')}")

    for i in range(max(1, args.frames)):
        d.get_screen()                         # 抓一帧到 d.screen（也保证游戏在前台）
        screen = d.screen
        print(f"\n  ── 第 {i + 1} 帧  尺寸={None if screen is None else screen.shape} ──")

        # ① 区域标签（find_portal）
        try:
            portal = d.find_portal()
        except Exception as exc:               # noqa: BLE001
            print(f"    find_portal 异常：{type(exc).__name__}: {exc}")
            portal = None
        print(f"    find_portal → {portal}")

        # ② 当前区域名（get_now_area：读左上角「XX 区域」）
        try:
            area = d.get_now_area()
        except Exception as exc:               # noqa: BLE001
            print(f"    get_now_area 异常：{type(exc).__name__}: {exc}")
            area = None
        print(f"    get_now_area → {area!r}")

        # ③ 画框核对：把 portal 框画在帧上（作者铁律：不画框不算识别成功）
        vis = screen.copy() if screen is not None else None
        if vis is not None and portal and portal.get("score"):
            x1, x2, y1, y2 = portal["box"]
            cv2.rectangle(vis, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 3)
            cv2.putText(vis, f"portal {portal.get('type')} s={portal.get('score')}",
                        (int(x1), max(18, int(y1) - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            cv2.putText(vis, f"bias={d.portal_bias(portal)}",
                        (int(x1), min(int(y2) + 24, 1060)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        if vis is not None:
            out = PROJECT / "debug" / "shots" / f"asud_probe_{i + 1}.png"
            cv2.imwrite(str(out), vis)
            print(f"    画框图 → {out}")

        if i + 1 < args.frames:
            time.sleep(args.interval)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
