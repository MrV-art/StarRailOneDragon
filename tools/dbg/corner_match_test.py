# -*- coding: utf-8 -*-
"""实验：**角点模板匹配** —— 靠可见的 2~3 个角认出事件框（作者 2026-11-30 提案 A）。

思路：
  ① 从 4K 素材里裁出画框的 **4 个角**（含金色花纹 + 紫边），作为小模板；
  ② 在场景里多尺度匹配这 4 个角（灰度，尺寸 0.35~1.0）；
  ③ 收集命中（分数≥阈值、且互相不重叠）；
  ④ **几何一致性**：任意两个角命中的距离/方向要符合"矩形的边"（横边 dx≫dy，竖边 dy≫dx），
     且长宽比落在 0.45~1.0；
  ⑤ 由命中的角推整框（缺的角用对称补）。

输出：每个用例的角命中数、推定框、以及一张标注图。
"""

from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2
import numpy as np

ASSETS = ROOT / "assets" / "images" / "screen" / "divergent_universe"
SHOTS = ROOT / "debug" / "shots"
CORNER_REL = 0.22          # 角模板边长 = 素材宽/高的 22%
MIN_SCORE = 0.55


def load(path: Path) -> np.ndarray:
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def build_corner_templates():
    """从 4K 素材裁 4 角（左上/右上/右下/左下）。"""
    out = []
    for name in ("event_4k_near.png", "event_4k_near2.png"):
        p = ASSETS / name
        if not p.is_file():
            continue
        img = load(p)
        h, w = img.shape[:2]
        cw, ch = int(w * CORNER_REL), int(h * CORNER_REL)
        out.append(("TL", img[0:ch, 0:cw]))
        out.append(("TR", img[0:ch, w - cw:w]))
        out.append(("BR", img[h - ch:h, w - cw:w]))
        out.append(("BL", img[h - ch:h, 0:cw]))
    return out


def match_corners(frame_gray: np.ndarray, tpls, scales=(0.35, 0.5, 0.7, 1.0),
                  max_hits_per_corner: int = 1):
    """返回 [(name, score, (x,y,w,h))]。"""
    hits = []
    for name, tpl in tpls:
        g = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        best = (0.0, None)
        for s in scales:
            tt = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            if tt.shape[0] >= frame_gray.shape[0] or tt.shape[1] >= frame_gray.shape[1]:
                continue
            res = cv2.matchTemplate(frame_gray, tt, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (mx, (loc[0], loc[1], tt.shape[1], tt.shape[0]))
        if best[1] is not None and best[0] >= MIN_SCORE:
            hits.append((name, best[0], best[1]))
    # 每个位置只保留分数最高的一个
    hits.sort(key=lambda t: -t[1])
    kept = []
    for h in hits:
        x, y, w, hh = h[2]
        cx, cy = x + w / 2, y + hh / 2
        if all(abs(cx - (k[2][0] + k[2][2] / 2)) > 30 or abs(cy - (k[2][1] + k[2][3] / 2)) > 30
               for k in kept):
            kept.append(h)
        if len(kept) >= max_hits_per_corner * 4:
            break
    return kept


def infer_box(hits):
    """用命中的角推整框：返回 (box, 说明) 或 (None, 原因)。"""
    if len(hits) < 2:
        return None, f"角命中不足（{len(hits)}）"
    centers = {n: (x + w / 2, y + h / 2, w, h) for (n, _s, (x, y, w, h)) in hits}
    for (a, b) in combinations(centers.keys(), 2):
        ax, ay, aw, ah = centers[a]
        bx, by, bw, bh = centers[b]
        dx, dy = abs(bx - ax), abs(by - ay)
        # 横边：相邻的左右角（同高、水平拉开）
        if dx > 1.2 * aw and dy < 0.6 * max(ah, bh):
            bw_total = dx + (aw + bw) / 2
            bh_total = (ah + bh) / 2
            if not (0.45 <= bw_total / max(1.0, bh_total) <= 1.05):
                continue
            y0 = min(ay - ah / 2, by - bh / 2)
            x0 = min(ax - aw / 2, bx - bw / 2)
            return ((x0, y0), (x0 + bw_total, y0 + bh_total)), f"横边 {a}-{b}"
        # 竖边：上下角（同列、竖直拉开）
        if dy > 1.2 * ah and dx < 0.6 * max(aw, bw):
            bh_total = dy + (ah + bh) / 2
            bw_total = (aw + bw) / 2
            if not (0.45 <= bw_total / max(1.0, bh_total) <= 1.05):
                continue
            x0 = min(ax - aw / 2, bx - bw / 2)
            y0 = min(ay - ah / 2, by - bh / 2)
            return ((x0, y0), (x0 + bw_total, y0 + bh_total)), f"竖边 {a}-{b}"
    return None, "有命中但几何不一致（不像同一个矩形）"


def main() -> int:
    tpls = build_corner_templates()
    print(f"  角模板：{[n for n, _ in tpls]}（阈值 {MIN_SCORE}）", flush=True)
    cases = [
        ("_diag3.png", "事件被挡一角（当前问题）"),
        ("_all_boxes.png", "事件完整可见"),
        ("_ev_diag.png", "只有左上角灯泡（负）"),
        ("_after_login_entry.png", "刚进局内"),
        ("_flow_after6.png", "贴到画框前（重遮挡）"),
    ]
    for name, why in cases:
        p = SHOTS / name
        if not p.is_file():
            print(f"  {name}: 缺文件")
            continue
        img = load(p)
        k = img.shape[1] / 1920.0          # 统一到 1920 空间
        small = cv2.resize(img, (1920, 1080))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hits = match_corners(gray, tpls)
        box, why2 = infer_box(hits)
        print(f"  {name}（{why}）⇒ 角命中 {len(hits)} 个 "
              f"{[(n, round(s, 2)) for (n, s, _b) in hits]} ⇒ {why2}", flush=True)
        if box:
            cx = (box[0][0] + box[1][0]) / 2
            cy = (box[0][1] + box[1][1]) / 2
            bw = box[1][0] - box[0][0]
            bh = box[1][1] - box[0][1]
            print(f"      推定框 cx={cx:.0f} cy={cy:.0f} {bw:.0f}x{bh:.0f}", flush=True)
        vis = img.copy()
        for (n, s, (x, y, w, h)) in hits:
            cv2.rectangle(vis, (int(x * k), int(y * k)), (int((x + w) * k), int((y + h) * k)),
                          (0, 255, 0), 4)
        if box:
            cv2.rectangle(vis, (int(box[0][0] * k), int(box[0][1] * k)),
                          (int(box[1][0] * k), int(box[1][1] * k)), (0, 0, 255), 6)
        cv2.imwrite(str(SHOTS / f"_corner_{name}"), cv2.resize(vis, (1280, 720)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
