"""旁观记录：作者手动操作游戏时，我这边只"看"，绝不动手。

设计（闭环纪律：只观测、不介入）
--------------------------------
* **不发任何输入**（不按键、不点击、不转视角）；
* 每秒记录一行状态：窗口尺寸 / 阶段行 / 界面类型 / 是否有 F 提示 / 门框与门宽 / 屏幕指纹；
* 每 2 秒存一张 1920×1080 帧，供事后对齐"作者在做什么 → 画面怎么变"；
* 窗口不在时**不崩**，只记 `window=missing`，等它出现（作者会自己开游戏）。

输出：
  ``debug/manual/<时间戳>/{status.jsonl, frames/*.jpg}``

用法::

    python tools\\dbg\\observe_manual.py --seconds 1800
"""

from __future__ import annotations

import argparse
import ctypes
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
sys.path.insert(0, str(PROJECT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(description="旁观记录（只读，不动游戏）")
    ap.add_argument("--seconds", type=float, default=1800.0)
    ap.add_argument("--frame-every", type=float, default=2.0)
    args = ap.parse_args()

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:                        # noqa: BLE001
        pass

    import cv2
    import numpy as np
    import win32gui

    from sr_od.app.div_uni.m7a_port import runner as R

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = PROJECT / "debug" / "manual" / stamp
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    status_path = out_dir / "status.jsonl"
    print(f"  旁观目录: {out_dir}")

    from mss import mss

    sct = mss()

    def find_game():
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                found.append(h)
            return True

        win32gui.EnumWindows(cb, None)
        return (found[0], win32gui.GetClientRect(found[0])) if found else (None, None)

    t0 = time.monotonic()
    next_frame = 0.0
    idx = 0
    last_print = 0.0
    with status_path.open("w", encoding="utf-8") as log:
        while time.monotonic() - t0 < args.seconds:
            h, rect = find_game()
            row = {"t": round(time.monotonic() - t0, 1)}
            if h is None:
                row["window"] = "missing"
            else:
                x, y, w, _ = win32gui.GetWindowRect(h)
                row.update({"window": "ok", "client": [rect[2], rect[3]], "origin": [x, y]})
                try:
                    img = np.asarray(sct.grab({"left": x, "top": y, "width": max(1, w),
                                               "height": max(1, rect[3] + (win32gui.GetWindowRect(h)[3] - y - rect[3]))}))
                    bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
                    if bgr.shape[1] != 1920 or bgr.shape[0] != 1080:
                        bgr = cv2.resize(bgr, (1920, 1080))
                    row["stage"] = R._ocr_line(R.RESET_CROP_STAGE)
                    try:
                        row["f"] = bool(R._f_prompt())
                        row["label"] = (R._prompt_label() or "") if row["f"] else ""
                    except Exception:            # noqa: BLE001
                        row["f"] = None
                    try:
                        box = R._find_door_by_eyes(bgr=bgr)
                        row["door"] = box
                        row["door_w"] = R._door_width(box)
                    except Exception:            # noqa: BLE001
                        row["door"] = None
                    if time.monotonic() - t0 >= next_frame:
                        idx += 1
                        p = frames_dir / f"{idx:05d}.jpg"
                        cv2.imwrite(str(p), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                        row["frame"] = p.name
                        next_frame = time.monotonic() - t0 + args.frame_every
                except Exception as exc:         # noqa: BLE001
                    row["capture_error"] = f"{type(exc).__name__}"
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            if time.monotonic() - last_print >= 10:
                last_print = time.monotonic()
                print(f"  [{row['t']:6.1f}s] {row.get('window')} "
                      f"{row.get('client', '')} stage={row.get('stage', '')!r} "
                      f"door_w={row.get('door_w', 0)} f={row.get('f')}")
            time.sleep(1.0)
    print(f"  结束：帧 {idx} 张，状态 {status_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
