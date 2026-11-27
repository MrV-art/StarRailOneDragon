"""方向箭头（▶▶▶）实验台：在历史帧里找"指路标记"，为出口定位服务。

背景（2026-11-27 17:5x）
------------------------
3/13 之后找不到门，已知线索：门在**台阶上方**，而我们一直在街面巡逻；
游戏里有 **▶▶▶ 方向标记**（黄色 / 青色），那就是现成的指路信号，一直没被利用。

本工具做的事：给一批帧，同时做 黄/青 两个 HSV 掩码，找**箭头状色块**
（面积、宽高比、填充率、水平排列的多块），把候选画框拼成一张表供人眼确认。

用法::

    python tools\\dbg\\arrow_lab.py                    # 扫 debug/probe 与 debug/shots
    python tools\\dbg\\arrow_lab.py --glob "debug/probe/01*.png" --top 12

产物：``debug\\arrows\\candidates.png``（候选画框拼图）+ 控制台列出每个候选的
帧名/坐标/面积/宽高比/色相，确认后即可裁模板。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
OUT = PROJECT / "debug" / "arrows"

#: 黄色 / 青色 两个区间（▶▶▶ 实测是这两种亮色）
RANGES = {
    "yellow": ((18, 110, 140), (38, 255, 255)),
    "cyan": ((80, 110, 140), (105, 255, 255)),
}


def main() -> int:
    ap = argparse.ArgumentParser(description="方向箭头候选搜索")
    ap.add_argument("--glob", default="debug/probe/*.png,debug/shots/*.png")
    ap.add_argument("--top", type=int, default=12, help="拼图里放几个候选")
    ap.add_argument("--area", type=int, default=250, help="最小面积")
    args = ap.parse_args()

    import cv2
    import numpy as np

    frames: list[Path] = []
    for g in args.glob.split(","):
        frames += sorted(PROJECT.glob(g.strip()))
    frames = [f for f in frames if f.is_file()]
    print(f"  扫描 {len(frames)} 帧")

    cands: list[dict] = []
    for f in frames:
        img = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for cname, (lo, hi) in RANGES.items():
            mask = cv2.inRange(hsv, np.array(lo), np.array(hi))
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                                    np.ones((5, 5), np.uint8), iterations=1)
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                x, y, w, h = cv2.boundingRect(c)
                area = w * h
                if area < args.area or area > 60000:
                    continue
                if w < 12 or h < 8:
                    continue
                ratio = w / max(1, h)
                if not (0.6 <= ratio <= 6.0):
                    continue
                fill = float(cv2.contourArea(c)) / max(1, area)
                if fill < 0.30:
                    continue
                cands.append({"file": f, "box": (x, y, x + w, y + h), "color": cname,
                              "area": area, "ratio": round(ratio, 2),
                              "fill": round(fill, 2)})
    cands.sort(key=lambda c: -c["area"])
    print(f"  候选 {len(cands)} 个；按面积排前 {min(args.top, len(cands))} 个：")
    for c in cands[:args.top]:
        (x1, y1, x2, y2) = c["box"]
        print(f"    {c['file'].name:<28} {c['color']:<6} (({x1},{y1}),({x2},{y2})) "
              f"area={c['area']:<6} ratio={c['ratio']} fill={c['fill']}")

    if not cands:
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    tiles = []
    for c in cands[:args.top]:
        img = cv2.imdecode(np.frombuffer(c["file"].read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        x1, y1, x2, y2 = c["box"]
        pad = 40
        a = img[max(0, y1 - pad):min(img.shape[0], y2 + pad),
                max(0, x1 - pad):min(img.shape[1], x2 + pad)]
        if a.size == 0:
            continue
        a = cv2.resize(a, (220, 140), interpolation=cv2.INTER_AREA)
        cv2.rectangle(a, (0, 0), (a.shape[1] - 1, a.shape[0] - 1), (0, 255, 0), 2)
        cv2.putText(a, f"{c['file'].stem[:12]} {c['color']}", (4, 16),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 0), 1)
        tiles.append(a)
    if tiles:
        cols = 4
        rows = (len(tiles) + cols - 1) // cols
        th, tw = tiles[0].shape[:2]
        sheet = np.zeros((rows * (th + 4), cols * (tw + 4), 3), np.uint8)
        for i, t in enumerate(tiles):
            r, c = divmod(i, cols)
            sheet[r*(th+4):r*(th+4)+th, c*(tw+4):c*(tw+4)+tw] = t
        p = OUT / "candidates.png"
        cv2.imwrite(str(p), sheet)
        print(f"  拼图 → {p}（绿框是候选，人眼确认哪块是 ▶▶▶）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
