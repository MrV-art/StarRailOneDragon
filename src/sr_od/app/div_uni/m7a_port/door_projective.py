# -*- coding: utf-8 -*-
"""门检测 · **投影校正**（用线性代数处理斜视角）—— 原型验证用。

作者 2026-11-29 的建议：3D 游戏里斜视角很常见，能不能用线性代数变换处理。
对，这里正是**单应性（homography）**的经典用法：

    ① 粉色门是已知颜色 ⇒ HSV 阈值拿到门的多边形（近似矩形 4 角点）
    ② 用 `cv2.getPerspectiveTransform` 把该四边形**拉正**成标准矩形
       （等价于把斜视角下的门"转回正对镜头"）
    ③ 在拉正后的图里跑眼睛模板匹配 —— 此时只有缩放没有透视畸变，
       模板匹配分显著上升，也不会再出现"一只眼 0.69、另一只 0.60"的偏斜
    ④ 眼睛中心用 `warpPerspective` 的**逆变换**映射回原图坐标

优点：斜视角不再是问题（这是纯几何）；缺点：粉色阈值在霓虹/粉色建筑上会误抓，
所以必须**要求拉正后能检出 ≥2 只眼睛**才算门（这道语义闸门不能省）。
"""

from __future__ import annotations

import cv2
import numpy as np

#: 粉色门 HSV 范围（RGB 约 #E080B0 附近；实测门体偏粉紫）
# ★ 2026-11-29 15:2x 实测修正：门体 HSV 中位数是 **H=113 S=84 V=117**（偏蓝的粉紫），
#   原来写 140~175（洋红）完全抓不到门，只抓到街上的洋红霓虹。
# ★ 2026-11-29 18:4x **回退窄范围**：扩到 H95~178 后掩膜占全帧 34.7%（把青色树叶、
#   紫色建筑全算成"粉色"），门被并进 320 万像素的大团里 ⇒ 轮廓法彻底失效。
#   结论：**颜色不能当门的主判据**（与 §8.1 的旧结论一致）；这个模块只做候选/原型，
#   真正的门检测走"两只白眼"模板（实测远距分数 0.83，框正好套住整门）。
PINK_LO = np.array([98, 40, 70])
PINK_HI = np.array([140, 255, 255])

#: 拉正后的标准尺寸（宽 x 高）—— 与门的真实宽高比接近（1:2）
CANON_W, CANON_H = 120, 240


def find_pink_quads(bgr: np.ndarray, min_area_ratio: float = 0.002) -> list[np.ndarray]:
    """返回**所有**候选门的 4 角点（按面积降序）。

    ★ 2026-11-29 15:3x 实测：单取最大粉色轮廓会抓到顶部粉紫色牌匾（126x95 的横条）。
      所以这里返回候选列表，由调用方用"拉正后能否检出 ≥2 只眼"做语义筛选。
    """
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, PINK_LO, PINK_HI)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        area = cv2.contourArea(c)
        if area < min_area_ratio * w * h:
            continue
        rect = cv2.minAreaRect(c)
        (cx, cy), (rw, rh), ang = rect
        if rw < 20 or rh < 20:
            continue
        long_side, short_side = max(rw, rh), min(rw, rh)
        ratio = long_side / short_side
        # 2026-11-29 18:2x：实测门的图像长宽比只有 1.34（223x298），旧下界 1.35 刚好卡掉它
        if not (1.15 <= ratio <= 3.2):
            continue
        fill = area / (rw * rh + 1e-6)
        if fill < 0.55:
            continue
        if not (0.20 * h <= cy <= 0.85 * h):   # 门在画面中下部
            continue
        # ★ 图像平面上必须"竖着"：门是竖长条，横条牌匾/招牌一律排除
        bx, by, bw, bh = cv2.boundingRect(c)
        if bh < 1.25 * bw:
            continue
        out.append((area, cv2.boxPoints(rect).astype("float32")))
    out.sort(key=lambda t: -t[0])
    return [q for _a, q in out]


def find_pink_quad(bgr: np.ndarray, min_area_ratio: float = 0.002) -> np.ndarray | None:
    """兼容旧接口：返回面积最大的候选。"""
    """返回门的 4 角点（float32 4x2），失败返回 None。"""
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, PINK_LO, PINK_HI)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    best_area = 0.0
    for c in cnts:
        area = cv2.contourArea(c)
        if area < min_area_ratio * w * h:
            continue
        rect = cv2.minAreaRect(c)
        (cx, cy), (rw, rh), ang = rect
        if rw < 8 or rh < 8:
            continue
        long_side, short_side = max(rw, rh), min(rw, rh)
        ratio = long_side / short_side
        if not (1.2 <= ratio <= 4.5):        # 门是竖长条
            continue
        # 填充率：门是实心矩形，街区霓虹通常不规则
        fill = area / (rw * rh + 1e-6)
        if fill < 0.55:
            continue
        if area > best_area:
            best_area = area
            best = cv2.boxPoints(rect).astype("float32")
    return best


def rectify(bgr: np.ndarray, quad: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """把四边形拉正成 CANON_W x CANON_H；返回 (拉正图, 3x3 变换矩阵)。"""
    # 角点排序：左上/右上/右下/左下
    s = quad.sum(axis=1)
    d = np.diff(quad, axis=1).ravel()
    ordered = np.array([quad[np.argmin(s)], quad[np.argmin(d)],
                        quad[np.argmax(s)], quad[np.argmax(d)]], dtype="float32")
    dst = np.array([[0, 0], [CANON_W - 1, 0],
                    [CANON_W - 1, CANON_H - 1], [0, CANON_H - 1]], dtype="float32")
    M = cv2.getPerspectiveTransform(ordered, dst)
    warped = cv2.warpPerspective(bgr, M, (CANON_W, CANON_H))
    return warped, M


def count_eyes(rect_img: np.ndarray, tpl_gray: np.ndarray,
               threshold: float = 0.45) -> list[tuple[float, float, float]]:
    """在拉正图里数眼睛（模板按高度自适应缩放）。返回 [(score, cx, cy), ...]。"""
    g = cv2.cvtColor(rect_img, cv2.COLOR_BGR2GRAY)
    # 眼睛在门上约占 22% 宽，据此把模板缩到对应尺寸
    side = max(12, int(CANON_W * 0.22))
    t = cv2.resize(tpl_gray, (side, side), interpolation=cv2.INTER_AREA)
    if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]:
        return []
    res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    eyes = []
    work = res.copy()
    for _ in range(6):
        _, mx, _, loc = cv2.minMaxLoc(work)
        if mx < threshold:
            break
        cx = loc[0] + side / 2.0
        cy = loc[1] + side / 2.0
        eyes.append((float(mx), cx, cy))
        # 抑制邻域，避免同一只眼被反复检出
        x0 = max(0, int(loc[0] - side * 0.6)); x1 = min(work.shape[1], int(loc[0] + side * 0.6))
        y0 = max(0, int(loc[1] - side * 0.6)); y1 = min(work.shape[0], int(loc[1] + side * 0.6))
        work[y0:y1, x0:x1] = -1.0
    return eyes


def find_door_projective(bgr: np.ndarray, tpl_gray: np.ndarray,
                         min_eyes: int = 2) -> tuple[tuple, bool, dict] | None:
    """投影校正法找门。返回 ((p1, p2), open_eyes, info) 或 None。"""
    best = None
    for quad in find_pink_quads(bgr)[:6]:      # 最多试 6 个候选
        rect_img, M = rectify(bgr, quad)
        eyes = count_eyes(rect_img, tpl_gray)
        if len(eyes) < min_eyes:
            continue
        score = sum(e[0] for e in eyes[:2])
        if best is None or score > best[0]:
            x, y, w, h = cv2.boundingRect(quad.astype("int32"))
            best = (score, ((x, y), (x + w, y + h)), {
                "quad": quad.tolist(),
                "eyes": [(round(e[0], 3), round(e[1], 1), round(e[2], 1)) for e in eyes],
                "canon_pink_ratio": float((cv2.inRange(
                    cv2.cvtColor(rect_img, cv2.COLOR_BGR2HSV), PINK_LO, PINK_HI) > 0).mean()),
            })
    if best is None:
        return None
    return best[1], True, best[2]
