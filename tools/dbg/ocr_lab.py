"""OCR 实验台：对**同一块界面区域**跑多种前处理，比较识别结果。

作者判断（2026-11-27 16:5x）：图鉴采集不稳的根因是 **OCR 识别不准** ——
"如果 OCR 正常，脚本就能识别出列表并拖到合适位置停下"。
所以这里先把 OCR 本身的问题量化：同一块区域，哪种前处理能让文字识别得更准。

用法::

    python tools\\dbg\\ocr_lab.py                      # 取当前画面，跑列表区
    python tools\\dbg\\ocr_lab.py --crop 0.03 0.13 0.26 0.72
    python tools\\dbg\\ocr_lab.py --file debug\\shots\\xxx-clean.png   # 用已有图

产物
----
``debug\\ocr\\<时间>-<tag>\\``：
  * ``raw.png`` / ``x2.png`` / ``x3.png`` / ``clahe_x2.png`` / ``sharp_x2.png`` —— 各前处理图
  * ``report.txt`` —— 每个变体的识别行（按 y 排序，带分数）

每种前处理都打印识别行，人工对一遍就知道谁准。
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
OUT_ROOT = PROJECT / "debug" / "ocr"
sys.path.insert(0, str(PROJECT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser(description="OCR 前处理对比实验台")
    ap.add_argument("--file", default="", help="用已有图片（默认现场截图）")
    ap.add_argument("--crop", nargs=4, type=float, default=None,
                    metavar=("X", "Y", "W", "H"), help="归一化裁剪（默认图鉴左侧列表）")
    ap.add_argument("--tag", default="list", help="输出目录标记")
    args = ap.parse_args()

    import cv2
    import numpy as np

    crop = tuple(args.crop) if args.crop else (0.03, 0.13, 0.26, 0.72)

    if args.file:
        path = Path(args.file)
        if not path.is_absolute():
            path = PROJECT / path
        bgr = cv2.imread(str(path))
        if bgr is None:
            print(f"  ✗ 读不了 {path}")
            return 2
    else:
        from one_dragon.base.controller.pc_controller_base import PcControllerBase

        ctl = PcControllerBase(screenshot_method="mss")
        ctl.game_win.win_title = "崩坏：星穹铁道"
        if not ctl.init_game_win():
            print("  ✗ 找不到游戏窗口")
            return 2
        bgr = cv2.cvtColor(np.asarray(ctl.get_screenshot()), cv2.COLOR_RGB2BGR)

    h, w = bgr.shape[:2]
    x1, y1 = int(crop[0] * w), int(crop[1] * h)
    x2, y2 = int((crop[0] + crop[2]) * w), int((crop[1] + crop[3]) * h)
    region = bgr[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
    print(f"  区域 {region.shape[1]}x{region.shape[0]}（原图 {w}x{h}）")

    stamp = time.strftime("%H%M%S")
    out_dir = OUT_ROOT / f"{stamp}-{args.tag}"
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_dir / "raw.png"), region)

    variants: dict[str, "np.ndarray"] = {
        "raw": region,
        "x2": cv2.resize(region, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC),
        "x3": cv2.resize(region, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC),
    }
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    clahe_bgr = cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR)
    variants["clahe_x2"] = cv2.resize(clahe_bgr, None, fx=2.0, fy=2.0,
                                     interpolation=cv2.INTER_CUBIC)
    blur = cv2.GaussianBlur(region, (0, 0), 1.2)
    sharp = cv2.addWeighted(region, 1.6, blur, -0.6, 0)
    variants["sharp_x2"] = cv2.resize(sharp, None, fx=2.0, fy=2.0,
                                      interpolation=cv2.INTER_CUBIC)

    # ---- 引擎（复用线上同一个 onnxocr，确保可比）----
    from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

    eng = _OcrEngine()
    lines: list[str] = []

    for name, img in variants.items():
        cv2.imwrite(str(out_dir / f"{name}.png"), img)
        try:
            res = eng.recognize(img)
        except Exception as exc:             # noqa: BLE001
            print(f"  ✗ {name}: {type(exc).__name__}: {exc}")
            continue
        items = []
        for box, (text, score) in (res or []):
            t = (text or "").strip()
            if not t:
                continue
            ys = [p[1] for p in box]
            items.append((int(sum(ys) / len(ys)), t, float(score)))
        items.sort()
        scale = {"raw": 1.0, "x2": 2.0, "x3": 3.0, "clahe_x2": 2.0, "sharp_x2": 2.0}[name]
        print(f"\n  === {name}（{len(items)} 行）===")
        lines.append(f"=== {name}（{len(items)} 行）===")
        for y, t, sc in items:
            print(f"    y={int(y / scale):4d}  {sc:.3f}  {t}")
            lines.append(f"  y={int(y / scale):4d}  {sc:.3f}  {t}")

    (out_dir / "report.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n  产物：{out_dir}（raw/x2/x3/clahe_x2/sharp_x2 + report.txt）")
    print("  核对方法：直接看 raw.png，把真实文字与各变体的输出对一遍")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
