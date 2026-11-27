"""录制游戏画面，用来"回放"参考实现（M7A）在一个区域里的完整过程。

背景（2026-11-28 00:0x，作者方案）
--------------------------------
既然 M7A 能跑通而我们卡住，就不该继续猜判据 —— **录下来逐帧对照**：
它每一步看到什么、在哪一帧认出区域/门，我们照着搬。

分辨率约定（已实测，tools\\dbg\\res_scale_test.py）
------------------------------------------------
游戏客户区 3840x2160；一条龙归一化到 1920x1080，缩放正好 2.000、几何精确线性。
所以这里默认**缩到 1920x1080 存**（省一半空间、坐标与移植版完全一致）；
需要 4K 原图时加 ``--native``。

用法::

    python tools\\dbg\\record_ref.py --seconds 240          # 录 4 分钟
    python tools\\dbg\\record_ref.py --fps 5 --seconds 600
    # 提前停止：在会话目录里新建 STOP 文件

产物
----
``debug\\m7a_ref\\<时间戳>\\frames\\000001.jpg …`` + ``manifest.json``（帧数/窗口/缩放）
"""

from __future__ import annotations

import argparse
import json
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
OUT_ROOT = PROJECT / "debug" / "m7a_ref"


def set_dpi_aware() -> None:
    """声明**每显示器 DPI 感知**。

    ★ 2026-11-28 00:0x 踩过：不声明时 Windows 会把 4K 窗口虚拟化成 1920x1080，
      ``GetWindowRect`` 只返回四分之一大小，而 mss 抓的是物理像素 ⇒ 录出来是
      **整屏左上角的 1/4**（画面正确但只有一角）。声明后 rect = 3840x2160。
    """
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # PER_MONITOR_AWARE
    except Exception:                        # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:                    # noqa: BLE001
            pass


def find_game_window() -> tuple[int, int, int, int] | None:
    """返回游戏窗口的客户区屏幕矩形 (left, top, right, bottom)。"""
    import win32gui

    hits: list[int] = []

    def _cb(h, _):
        try:
            if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                hits.append(h)
        except Exception:                    # noqa: BLE001
            pass

    win32gui.EnumWindows(_cb, None)
    if not hits:
        return None
    hwnd = hits[0]
    try:
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.3)
    except Exception:                        # noqa: BLE001
        pass
    l, t, r, b = win32gui.GetClientRect(hwnd)
    # 客户区 → 屏幕坐标
    sx, sy = win32gui.ClientToScreen(hwnd, (l, t))
    ex, ey = win32gui.ClientToScreen(hwnd, (r, b))
    return (sx, sy, ex, ey)


def main() -> int:
    ap = argparse.ArgumentParser(description="录制游戏画面（参考实现回放用）")
    ap.add_argument("--seconds", type=float, default=240.0)
    ap.add_argument("--fps", type=float, default=3.0)
    ap.add_argument("--native", action="store_true", help="保存 4K 原图（默认缩到 1920x1080）")
    ap.add_argument("--quality", type=int, default=65)
    ap.add_argument("--tag", default="m7a-divergent")
    args = ap.parse_args()

    import cv2
    import mss
    import numpy as np

    set_dpi_aware()
    rect = find_game_window()
    if rect is None:
        print("  ✗ 找不到游戏窗口（标题含「星穹铁道」）")
        return 2
    sx, sy, ex, ey = rect
    w, h = ex - sx, ey - sy
    print(f"  游戏客户区 {w}x{h} @ ({sx},{sy})")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = OUT_ROOT / f"{stamp}-{args.tag}"
    frames_dir = out / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    stop_file = out / "STOP"
    manifest = {"start": stamp, "client": [w, h], "origin": [sx, sy],
                "fps": args.fps, "native": bool(args.native), "frames": 0}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8")

    interval = 1.0 / max(0.5, args.fps)
    n = 0
    t0 = time.monotonic()
    with mss.mss() as sct:
        while time.monotonic() - t0 < args.seconds:
            if stop_file.exists():
                print("  收到 STOP 文件 ⇒ 停止录制")
                break
            t_frame = time.monotonic()
            try:
                raw = sct.grab({"left": sx, "top": sy, "width": w, "height": h})
                img = np.asarray(raw)[:, :, :3]        # BGRA → BGR
            except Exception as exc:                   # noqa: BLE001
                print(f"  ✗ 抓图失败：{type(exc).__name__}: {exc}")
                break
            if not args.native and (w, h) != (1920, 1080):
                img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), args.quality])
            if ok:
                n += 1
                (frames_dir / f"{n:06d}.jpg").write_bytes(buf.tobytes())
            if n % 30 == 0:
                print(f"    {n} 帧  {time.monotonic() - t0:.0f}s", flush=True)
            dt = interval - (time.monotonic() - t_frame)
            if dt > 0:
                time.sleep(dt)

    manifest["frames"] = n
    manifest["seconds"] = round(time.monotonic() - t0, 1)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    print(f"\n  录制结束：{n} 帧 / {manifest['seconds']}s → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
