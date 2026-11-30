# -*- coding: utf-8 -*-
"""实验：**斜视角**下事件画框能不能识别（作者 2026-11-30 提问）。

三种手段，全离线（只抓一帧，不发任何输入）：
  ① 现状：`find_event_boxes`（模板直接匹配）
  ② **斜切模板**（线性变换）：把模板横向压扁 0.9/0.8/0.7/0.6/0.5，再匹配
     —— 斜看一个平面矩形，近似就是"一边被压扁"
  ③ **透视矫正**：用 HSV 紫色外壳找四边形 → `getPerspectiveTransform` 拉正成矩形
     → 在拉正后的图上匹配模板（真正的射影归一化）

输出每种的最高分与命中位置，并存一张标注图供肉眼核对。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2
import numpy as np

OUT = ROOT / "debug" / "shots"
ASSETS = ROOT / "assets" / "images" / "screen" / "divergent_universe"


def load_template() -> np.ndarray:
    return cv2.imdecode(np.fromfile(str(ASSETS / "event_4k_near.png"), dtype=np.uint8),
                        cv2.IMREAD_COLOR)


def match(frame: np.ndarray, tpl: np.ndarray, tag: str, log_lines: list):
    for scale in (1.0, 0.75, 0.6, 0.5):
        if scale != 1.0:
            t = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        else:
            t = tpl
        if t.shape[0] >= frame.shape[0] or t.shape[1] >= frame.shape[1]:
            continue
        res = cv2.matchTemplate(frame, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        log_lines.append(f"    {tag} scale={scale:.2f} 最高分={mx:.3f} 位置={loc}")
        if mx >= 0.55:
            return mx, loc, (t.shape[1], t.shape[0])
    return 0.0, None, None


def squeeze(tpl: np.ndarray, fx: float) -> np.ndarray:
    h, w = tpl.shape[:2]
    return cv2.resize(tpl, (max(8, int(w * fx)), h), interpolation=cv2.INTER_AREA)


def perspective_rects(frame: np.ndarray, log_lines: list) -> list:
    """用紫色 HSV 掩码找四边形，返回 (4 角点, 面积) 列表（按面积降序）。"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([135, 60, 60]), np.array([175, 255, 255]))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    h, w = frame.shape[:2]
    quads = []
    for c in cnts:
        area = cv2.contourArea(c)
        if area < 0.004 * h * w:
            continue
        peri = cv2.arcLength(c, True)
        for eps in (0.02, 0.04, 0.06):
            ap = cv2.approxPolyDP(c, eps * peri, True)
            if len(ap) == 4:
                quads.append((ap.reshape(4, 2).astype("float32"), area))
                break
    quads.sort(key=lambda t: -t[1])
    log_lines.append(f"    紫色四边形候选={len(quads)}（面积阈值 0.4% 画面）")
    return quads


def warp_quad(frame: np.ndarray, quad: np.ndarray, size=(336, 456)) -> np.ndarray:
    """按角点把四边形拉正成 size 大小的矩形。"""
    w, h = size
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype="float32")
    # 角点排序：左上、右上、右下、左下
    s = quad.sum(axis=1)
    d = np.diff(quad, axis=1).ravel()
    pts = np.zeros((4, 2), dtype="float32")
    pts[0] = quad[np.argmin(s)]
    pts[2] = quad[np.argmax(s)]
    pts[1] = quad[np.argmin(d)]
    pts[3] = quad[np.argmax(d)]
    M = cv2.getPerspectiveTransform(pts, dst)
    return cv2.warpPerspective(frame, M, (w, h))


def main() -> int:
    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)
    try:
        frame = R._frame_grab()
        if frame is None:
            print("  抓帧失败")
            return 1
        # 统一到 1920 空间做实验（与检测器一致）
        f = cv2.resize(frame, (1920, 1080))
        tpl = load_template()
        lines: list = []

        # ① 现状
        boxes = ET.find_event_boxes(frame)
        lines.append(f"  ① 现状 find_event_boxes = {len(boxes)} 个 "
                     f"{[[int(v) for p1 in b for v in p1] for b in boxes][:2]}")

        # ② 斜切模板
        best = (0.0, None, None, None)
        for fx in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
            t = tpl if fx == 1.0 else squeeze(tpl, fx)
            for scale in (1.0, 0.75, 0.6):
                tt = t if scale == 1.0 else cv2.resize(
                    t, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                if tt.shape[0] >= f.shape[0] or tt.shape[1] >= f.shape[1]:
                    continue
                res = cv2.matchTemplate(f, tt, cv2.TM_CCOEFF_NORMED)
                _, mx, _, loc = cv2.minMaxLoc(res)
                if mx > best[0]:
                    best = (mx, loc, fx, scale)
        lines.append(f"  ② 斜切模板 最高分={best[0]:.3f} "
                     f"压扁fx={best[2]} 缩放={best[3]} 位置={best[1]}")

        # ③ 透视矫正
        quads = perspective_rects(f, lines)
        best_p = 0.0
        for i, (q, area) in enumerate(quads[:4]):
            rect = warp_quad(f, q)
            res = cv2.matchTemplate(rect, cv2.resize(tpl, (336, 456)), cv2.TM_CCOEFF_NORMED)
            _, mx, _, _ = cv2.minMaxLoc(res)
            lines.append(f"    透视矫正 quad#{i} 面积={area:.0f} 拉正后最高分={mx:.3f}")
            best_p = max(best_p, mx)
            ok, buf = cv2.imencode(".png", rect)
            if ok and i == 0:
                buf.tofile(str(OUT / "_rectified.png"))
        if not quads:
            lines.append("    没有紫色四边形 ⇒ 这一帧做不了透视矫正")

        # 保存标注图
        vis = f.copy()
        if best[1] is not None:
            x, y = best[1]
            tw = int(tpl.shape[1] * best[2] * best[3])
            th = int(tpl.shape[0] * best[3])
            cv2.rectangle(vis, (x, y), (x + tw, y + th), (0, 255, 0), 4)
        for (q, _a) in quads[:2]:
            cv2.polylines(vis, [q.astype(int)], True, (0, 165, 255), 3)
        ok, buf = cv2.imencode(".png", vis)
        if ok:
            buf.tofile(str(OUT / "_angle_test.png"))

        for ln in lines:
            print(ln, flush=True)
        print("  已存 _angle_test.png（绿=斜切模板最佳位，橙=紫色四边形）；拉正图 _rectified.png",
              flush=True)
    finally:
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    sys.exit(main())
