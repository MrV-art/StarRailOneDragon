"""方向箭头（▸▸▸）检测：给出口定位提供"游戏自带的指路信号"。

实测（2026-11-27 18:0x，从历史帧裁切确认）
----------------------------------------
指路标记 = **青色/teal 的像素风三角箭头**，通常 2~3 个并排、半透明、朝向行进方向。
它出现在画面中部（地面/墙边），不随 HUD 变化。颜色比"门"稳定得多，
所以它是**免费的导航线索**：朝箭头走 = 朝游戏推荐的方向走。

用法::

    python tools\\dbg\\arrow_detect.py                 # 在自带帧上自测
    python tools\\dbg\\arrow_detect.py --file x.png    # 单帧
    python tools\\dbg\\arrow_detect.py --extract       # 从已知帧裁模板 → assets/du/guide_arrow.png

判据（纯颜色+形状，不依赖模板）：
  HSV 青色区间 → 形态学闭运算 → 轮廓筛选（面积/宽高比/填充率）
  → 按 x 邻近聚成"一组箭头" → 输出组的框与水平方向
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
ASSET = PROJECT / "assets" / "du" / "guide_arrow.png"

#: 青色（teal）区间：实测箭头是 H≈85~95、S 高、V 高
CYAN_LO = (78, 100, 130)
CYAN_HI = (102, 255, 255)


def detect_arrows(bgr, min_area: int = 120, max_area: int = 8000) -> list[dict]:
    """返回箭头组：[{box, cx, cy, area, count}]，按面积降序。"""
    import cv2
    import numpy as np

    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(CYAN_LO), np.array(CYAN_HI))
    # 只看画面中部（避开 HUD 与地面最下方的高光）
    band = np.zeros_like(mask)
    band[int(0.12 * h):int(0.80 * h), :] = 255
    mask = cv2.bitwise_and(mask, band)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)

    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        area = bw * bh
        if area < min_area or area > max_area:
            continue
        ar = bw / max(1, bh)
        if not (0.45 <= ar <= 2.6):
            continue
        fill = float(cv2.contourArea(c)) / max(1, area)
        if fill < 0.35:
            continue
        blobs.append({"box": (x, y, x + bw, y + bh), "cx": x + bw // 2, "cy": y + bh // 2,
                      "area": area, "w": bw, "h": bh, "fill": round(fill, 2)})

    # 按 y 相近 + x 相邻 聚组（一组箭头通常 2~3 个，间距 < 3 倍宽度）
    blobs.sort(key=lambda b: (b["cy"], b["cx"]))
    groups: list[list[dict]] = []
    for b in blobs:
        placed = False
        for g in groups:
            last = g[-1]
            if abs(last["cy"] - b["cy"]) <= max(24, last["h"]) and \
                    abs(b["cx"] - last["cx"]) <= max(120, 3 * last["w"]):
                g.append(b)
                placed = True
                break
        if not placed:
            groups.append([b])

    out = []
    for g in groups:
        x1 = min(b["box"][0] for b in g)
        y1 = min(b["box"][1] for b in g)
        x2 = max(b["box"][2] for b in g)
        y2 = max(b["box"][3] for b in g)
        out.append({"box": ((x1, y1), (x2, y2)), "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
                    "area": sum(b["area"] for b in g), "count": len(g)})
    # ★ 2026-11-27 18:0x 收紧：实测真箭头「又宽又扁、2~4 个并排」；
    #   地面高光/UI 常是"接近方形、2 个" ⇒ 用 宽高比>=1.5 且 数量>=3 把误报压掉。
    out = [d for d in out
           if ((d["box"][1][0] - d["box"][0][0]) / max(1, d["box"][1][1] - d["box"][0][1])) >= 1.5
           and d["count"] >= 3]
    out.sort(key=lambda d: -d["area"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="方向箭头检测")
    ap.add_argument("--file", default="", help="单帧路径")
    ap.add_argument("--extract", action="store_true", help="从已知帧裁模板")
    args = ap.parse_args()

    import cv2
    import numpy as np

    if args.extract:
        src = PROJECT / "debug" / "probe" / "020005_to_door.png"
        img = cv2.imdecode(np.frombuffer(src.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        hits = detect_arrows(img)
        if not hits:
            print("  ✗ 没检测到箭头，无法裁模板")
            return 1
        (x1, y1), (x2, y2) = hits[0]["box"]
        pad = 6
        crop = img[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]
        ASSET.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".png", crop)
        ASSET.write_bytes(buf.tobytes())
        print(f"  模板 → {ASSET}（{crop.shape[1]}x{crop.shape[0]}，来自 {src.name}）")
        return 0

    files = []
    if args.file:
        files = [Path(args.file)]
    else:
        files = [PROJECT / "debug" / "probe" / n for n in
                 ("020005_to_door.png", "015950_turn_right.png",
                  "020054_enter_door.png", "023304_after_battle.png")]
    for f in files:
        if not f.is_file():
            print(f"  缺 {f.name}")
            continue
        img = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        hits = detect_arrows(img)
        print(f"  {f.name}: {len(hits)} 组")
        for d in hits[:3]:
            (x1, y1), (x2, y2) = d["box"]
            print(f"    (({x1},{y1}),({x2},{y2}))  面积 {d['area']}  箭头数 {d['count']}")
        if hits and not args.file:
            vis = img.copy()
            for d in hits[:3]:
                (x1, y1), (x2, y2) = d["box"]
                cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 2)
            OUT.mkdir(parents=True, exist_ok=True)
            p = OUT / f"{f.stem}_detected.png"
            cv2.imwrite(str(p), vis)
            print(f"    画框 → {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
