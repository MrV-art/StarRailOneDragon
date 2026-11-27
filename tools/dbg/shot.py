"""干净截图工具：给**图鉴/说明页/标定用**的取证截图。

为什么单独写一个（2026-11-27 10:0x）
------------------------------------
标定颜色判据和门模板时，需要的是**无遮挡、正视角、画面干净**的样本；
而 `probe_step.py` 会画一堆判据注记、`m2_live` 会带 HUD。这个工具只做三件事：

1. 存**正确颜色**的整帧（控制器给 RGB，cv2 要 BGR）；
2. 可选裁一块区域（归一化坐标 ``x y w h``）；
3. 可选把**当前判据的框**画上去（核对用），或反过来只存干净图。

用法::

    # 单张（整帧）
    python tools\\dbg\\shot.py --tag compendium

    # 裁一块（左上角原点，比例坐标）
    python tools\\dbg\\shot.py --tag door_ref --crop 0.30 0.20 0.40 0.45

    # 连拍 N 张（你翻页，我抓图）
    python tools\\dbg\\shot.py --tag pages --series 6 --interval 2.5

    # 加画框（把门/颜色候选框套上去核对）
    python tools\\dbg\\shot.py --tag check --boxes

产物：``debug\\shots\\<时间>-<tag>.png``（外加跳过画框的 ``-clean.png`` 版本）。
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
sys.path.insert(0, str(PROJECT / "src"))


def _boxes(frame) -> "object":
    """把当前判据（门框 / 颜色候选 / 事件框）画上去，供核对。"""
    import cv2

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner

    vis = frame.copy()
    items = []
    try:
        auto._set_screenshot_for_test(frame, pos=(0, 0))
    except Exception:                        # noqa: BLE001
        pass
    for name, fn in (("door", lambda: runner._door_box(_du())),
                     ("color", lambda: runner._find_random_door_color())):
        try:
            b = fn()
        except Exception as exc:             # noqa: BLE001
            print(f"    {name}: 判据异常 {type(exc).__name__}")
            continue
        items.append((name, b))
    try:
        evs = _du().detect_events() or []
    except Exception:                        # noqa: BLE001
        evs = []
    for i, b in enumerate(evs):
        items.append((f"ev{i}", b))
    for name, b in items:
        if not b:
            print(f"    {name}: 无")
            continue
        try:
            (x1, y1), (x2, y2) = b
        except Exception:                    # noqa: BLE001
            print(f"    {name}: 框格式不认识 {b!r}")
            continue
        cv2.rectangle(vis, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 2)
        cv2.putText(vis, name, (int(x1), max(14, int(y1) - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        print(f"    {name}: (({int(x1)},{int(y1)}),({int(x2)},{int(y2)}))")
    return vis


def _du():
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    return DivergentUniverse()


def main() -> int:
    ap = argparse.ArgumentParser(description="干净截图（标定/取证用）")
    ap.add_argument("--tag", default="shot", help="文件名标记")
    ap.add_argument("--crop", nargs=4, type=float, default=None,
                    metavar=("X", "Y", "W", "H"), help="归一化裁剪（0~1）")
    ap.add_argument("--boxes", action="store_true", help="把当前判据框画上去")
    ap.add_argument("--series", type=int, default=1, help="连拍张数")
    ap.add_argument("--interval", type=float, default=2.0, help="连拍间隔秒")
    ap.add_argument("--fake", default="", help="离线：用一张本地图当输入（调参用）")
    args = ap.parse_args()

    import cv2
    import numpy as np

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")

    if args.fake:
        bgr = cv2.imread(args.fake)
        if bgr is None:
            print(f"  ✗ 读不了 {args.fake}")
            return 2
        frames = [bgr]
    else:
        from one_dragon.base.controller.pc_controller_base import PcControllerBase
        from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge

        ctl = PcControllerBase(screenshot_method="mss")
        ctl.game_win.win_title = "崩坏：星穹铁道"
        if not ctl.init_game_win():
            print("  ✗ 找不到游戏窗口")
            return 2
        bridge.install_bridge(ctl)
        frames = []
        try:
            for i in range(max(1, args.series)):
                rgb = ctl.get_screenshot()
                if rgb is None:
                    print("  ✗ 取帧失败")
                    break
                frames.append(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR))
                if i + 1 < args.series:
                    time.sleep(args.interval)
        finally:
            try:
                b = bridge.current_input()
                if b:
                    b.release_all_keys("shot 收尾")
            except Exception:                # noqa: BLE001
                pass
            bridge.uninstall_bridge()

    for i, bgr in enumerate(frames):
        name = f"{stamp}-{args.tag}" + (f"-{i}" if len(frames) > 1 else "")
        img = bgr
        if args.crop:
            h, w = bgr.shape[:2]
            x, y, cw, ch = args.crop
            x1, y1 = int(x * w), int(y * h)
            x2, y2 = int((x + cw) * w), int((y + ch) * h)
            img = bgr[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        clean = OUT / f"{name}-clean.png"
        cv2.imwrite(str(clean), img)
        print(f"  ✓ 干净图 {clean}  {img.shape[1]}x{img.shape[0]}")
        if args.boxes:
            vis = _boxes(bgr)
            if args.crop:
                vis = vis[int(args.crop[1] * bgr.shape[0]):, :]
            path = OUT / f"{name}.png"
            cv2.imwrite(str(path), vis)
            print(f"  ✓ 带框图 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
