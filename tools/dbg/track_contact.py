"""接触标定观测：**每 0.5 秒**记录"贴着目标"时的画面证据，供事后推算距离。

作者 2026-11-28 20:1x：会分别贴上 **2 个事件** 和 **1 扇门**，然后让我推算距离。
所以这个工具只做一件事：高频、稳定地把"贴住瞬间"的可观测值记下来：

  阶段行 / F 提示 + 标签 / 门框（眼睛法）+ 门宽 / 全屏 OCR 里的交互关键词 / 帧文件

关键：**用 OneDragon 控制器抓 client-area**（不是窗口矩形）——
      早前旁观脚本按窗口矩形抓，带上标题栏 ⇒ 所有坐标相对屏幕整体偏移 39 px，
      F 检测恒为 False（实测过）。这里必须用控制器。

只读：脚本里没有任何按键/点击。

用法::

    python tools\\dbg\\track_contact.py --seconds 1500 --interval 0.5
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
sys.path.insert(0, str(PROJECT / "src"))

KEYS = ("战利品", "宝箱", "药箱", "事件", "调试台", "随意门", "奇物", "祝福")


def main() -> int:
    ap = argparse.ArgumentParser(description="接触标定观测（只读）")
    ap.add_argument("--seconds", type=float, default=1500.0)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--frame-every", type=float, default=1.0)
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = PROJECT / "debug" / "manual" / f"contact-{stamp}"
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    status = out_dir / "status.jsonl"
    print(f"  观测目录: {out_dir}（间隔 {args.interval}s，帧每 {args.frame_every}s）")

    t0 = time.monotonic()
    next_frame = 0.0
    idx = 0
    n = 0
    last_line = 0.0
    try:
        with status.open("w", encoding="utf-8") as log:
            while time.monotonic() - t0 < args.seconds:
                ts = time.monotonic() - t0
                row = {"t": round(ts, 1)}
                try:
                    auto.take_screenshot()
                    bgr = np.asarray(auto.screenshot)
                    row["stage"] = (auto.get_single_line_text(
                        crop=R.RESET_CROP_STAGE, max_retries=1) or "").strip()
                    try:
                        f = bool(R._f_prompt())
                        row["f"] = f
                        row["label"] = (R._prompt_label() or "") if f else ""
                    except Exception:            # noqa: BLE001
                        row["f"] = None
                    box = None
                    try:
                        box = R._find_door_by_eyes(bgr=bgr)
                    except Exception:            # noqa: BLE001
                        box = None
                    row["door"] = box
                    row["door_w"] = R._door_width(box)
                    row["door_h"] = (box[1][1] - box[0][1]) if box else 0
                    # 交互关键词（事件名/战利品等）：只在需要时做全屏 OCR（较慢）
                    if row["f"] or idx % 4 == 0:
                        auto.perform_ocr()
                        hits = []
                        for b, (txt, sc) in (auto.ocr_result or []):
                            if any(k in (txt or "") for k in KEYS):
                                try:
                                    tl, br = auto.calculate_text_position(b, False)
                                except Exception:        # noqa: BLE001
                                    continue
                                hits.append([txt, (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2])
                        row["texts"] = hits[:6]
                    if ts >= next_frame:
                        idx += 1
                        p = frames_dir / f"{idx:05d}.jpg"
                        cv2.imwrite(str(p), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
                        row["frame"] = p.name
                        next_frame = ts + args.frame_every
                    n += 1
                    if ts - last_line >= 2.0:
                        last_line = ts
                        print(f"  [{ts:6.1f}s] {row.get('stage','')!r} w={row.get('door_w',0):4d} "
                              f"h={row.get('door_h',0):4d} F={row.get('f')} {row.get('label','')!r}"
                              f" {row.get('texts') or ''}")
                except Exception as exc:         # noqa: BLE001
                    row["error"] = f"{type(exc).__name__}"
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
                log.flush()
                time.sleep(max(0.05, args.interval))
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("track_contact 收尾")
        bridge.uninstall_bridge()
    print(f"  结束：{n} 行，帧 {idx} 张 → {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
