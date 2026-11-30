# -*- coding: utf-8 -*-
"""实验：**被挡住一个角**时，用紫色边框的"部分轮廓"估出整个事件框。

作者 2026-11-30 观察：角色往往只挡一个角，另外三个角都看得见。
做法（不新写检测范式，只试原型）：
  ① HSV 紫掩码（只保留高饱和紫）
  ② 形态学闭运算把断开的三条边接起来
  ③ 取**最大轮廓**，允许它不是四边形（被挡的那角会缺口）
  ④ `cv2.minAreaRect` 估最小外接矩形 ⇒ 得到完整框
  ⑤ 用宽高比 / 面积 / 中心位置做校验

输出：候选框 + 三条边覆盖率（visible_ratio），并存图供肉眼核对。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2
import numpy as np

SHOTS = ROOT / "debug" / "shots"


def purple_mask(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, np.array([125, 45, 45]), np.array([178, 255, 255]))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    return m


def partial_box(bgr: np.ndarray, min_area_ratio: float = 0.004):
    """返回 [(box, visible_ratio)]，box 用 1920 空间坐标。"""
    h, w = bgr.shape[:2]
    k = w / 1920.0
    m = purple_mask(bgr)
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
        area = cv2.contourArea(c)
        if area < min_area_ratio * h * w:
            continue
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(c)
        if rw < 8 or rh < 8:
            continue
        long_side, short_side = max(rw, rh), min(rw, rh)
        if short_side < 40:
            continue
        aspect = short_side / long_side
        if not (0.35 <= aspect <= 1.0):
            continue
        # 可见比例：轮廓面积 / 外接矩形面积（被挡一角会明显 < 1）
        rect_area = rw * rh
        vis = area / max(1.0, rect_area)
        if not (0.35 <= vis <= 1.25):
            continue
        pts = cv2.boxPoints(((cx, cy), (rw, rh), ang))
        xs, ys = pts[:, 0] / k, pts[:, 1] / k
        box = ((float(xs.min()), float(ys.min())), (float(xs.max()), float(ys.max())))
        out.append((box, vis))
    return out


def main() -> int:
    cases = [
        ("_diag3.png", "事件被挡一角（当前问题）"),
        ("_all_boxes.png", "事件完整可见（正样本）"),
        ("_ev_diag.png", "只有左上角灯泡（负样本）"),
        ("_after_login_entry.png", "刚进局内，事件在右侧"),
        ("_flow_after6.png", "贴到画框前（几乎全挡）"),
    ]
    for name, why in cases:
        p = SHOTS / name
        if not p.is_file():
            print(f"  {name}: 缺文件")
            continue
        img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
        boxes = partial_box(img)
        print(f"  {name}（{why}）⇒ 候选 {len(boxes)} 个", flush=True)
        for b, vis in boxes[:2]:
            cx = (b[0][0] + b[1][0]) / 2
            cy = (b[0][1] + b[1][1]) / 2
            bw = b[1][0] - b[0][0]
            bh = b[1][1] - b[0][1]
            print(f"     cx={cx:.0f} cy={cy:.0f} {bw:.0f}x{bh:.0f} 可见比={vis:.2f}", flush=True)
        # 画图
        vis_img = img.copy()
        k = img.shape[1] / 1920.0
        for i, (b, v) in enumerate(boxes[:2]):
            cv2.rectangle(vis_img, (int(b[0][0] * k), int(b[0][1] * k)),
                          (int(b[1][0] * k), int(b[1][1] * k)),
                          (0, 255, 0) if i == 0 else (0, 0, 255), 6)
        small = cv2.resize(vis_img, (1280, 720))
        ok, buf = cv2.imencode(".png", small)
        if ok:
            buf.tofile(str(SHOTS / f"_partial_{name}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
