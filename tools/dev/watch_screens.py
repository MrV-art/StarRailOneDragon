# -*- coding: utf-8 -*-
"""**只读观察器**：作者手动操作时，把每一屏的 OCR 文本 + 截图记下来，
供事后把人工路径整理成状态机（2026-12-06 作者："我来指挥，你把路径记住，做状态机用"）。

* 只截图 + OCR，**不发任何按键/点击**（不会干扰手动操作）；
* 屏幕文字集合变化时写一行 JSONL 并保存该帧，屏不变则不重复记录；
* 停止：Ctrl+C，或删掉 `D:\\_GAME_miHoYoAutomation\\debug_shots\\divuni_guided\\STOP` 之外的唯一办法就是关掉进程。

用法（项目自带 venv）：
    D:\\_GAME_miHoYo_StarRail_OneDragon\\.venv\\Scripts\\python.exe ^
        D:\\_GAME_miHoYo_StarRail_OneDragon\\tools\\dev\\watch_screens.py --out D:\\_GAME_miHoYoAutomation\\debug_shots\\divuni_guided
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="输出目录（帧 + screens.jsonl）")
    ap.add_argument("--interval", type=float, default=2.0, help="采样间隔秒")
    ap.add_argument("--min-score", type=float, default=0.6, help="OCR 文本保留阈值")
    args = ap.parse_args()

    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                  # noqa: BLE001
            pass

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    jsonl = out / "screens.jsonl"

    # 复用项目里已有的截图/OCR（工作规矩：别另写第二个实现）
    from sr_od.app.div_uni.m7a_compat import frame_ops as D

    last_key = None
    n = 0
    print(f"[watch] 只观察不操作 · 输出 {out}", flush=True)
    while True:
        try:
            img = D.screenshot()
            if img is None:
                time.sleep(args.interval)
                continue
            items = D.ocr_items(img)
            texts = [t.strip() for t, s, _x, _y in items if s >= args.min_score and t.strip()]
            key = "|".join(sorted(set(texts)))
            if key and key != last_key:
                last_key = key
                n += 1
                ts = time.strftime("%H%M%S")
                frame = out / f"{ts}_{n:03d}.png"
                try:
                    import cv2
                    cv2.imwrite(str(frame), img)
                except Exception:                          # noqa: BLE001
                    frame = None
                rec = {
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "frame": str(frame) if frame else None,
                    "texts": texts,
                }
                with open(jsonl, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(f"[watch] {rec['ts']} 状态{n} · {len(texts)} 条文本 · {frame.name if frame else '-'}", flush=True)
            time.sleep(args.interval)
        except KeyboardInterrupt:
            print("[watch] 收到 Ctrl+C，退出", flush=True)
            return 0
        except Exception as exc:                           # noqa: BLE001
            print(f"[watch] 异常（继续）：{type(exc).__name__}: {exc}", flush=True)
            time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
