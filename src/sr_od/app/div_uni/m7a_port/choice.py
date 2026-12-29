"""选择页（奇物 / 祝福 / 方程 / 奇迹）的统一处理 —— **作者定的优先级**。

作者 2026-11-28 21:4x 定稿：
    黄标（图鉴未收集） > 绿标（可升级/推荐，**暂无素材，先不做**） > 无标
    同类并列时：星级高的优先（2★ > 1★），星级相同取**最左**。

为什么不用模板：
    M7A 用的是 15~24 像素的小模板（`new_relic/new_blessing/new_equation.png`），
    实测三者其实是**同一个颜色块**（HSV 中位 H20 S87 V240，米黄）；
    放大到 4K 只会插值糊掉边缘、匹配分下降。⇒ 改用**颜色占比 + 比例定位**，
    这套判据在 1080 和 4K 上完全等价（全用比例，不用像素绝对值）。

另外：第一次遇到带标卡的瞬间，自动把 **4K 原始帧** 存档到
``debug/marks/`` 供以后标定（作者要求"让脚本自己截一张作参考"）。
"""

from __future__ import annotations
from sr_od.app.div_uni.m7a_port.ocr_text import normalize

import sys
import time
from pathlib import Path

#: 选择页标题关键词（OCR 到任一即认为是选择页）
# ★ 2026-12-01 实机补两种措辞（作者裁定 A）：
#   过门后的奇迹选择页标题是「**选择你的奇迹**」（多一个"你的"，旧表没匹配上 ⇒ 判 unknown）；
#   同页左上还有「**愿力满盈**」，也一并认。
# ★ 2026-12-09 实机：4.7 的「惊世奇迹」黄标是**深色圆 + 黄书**，黄色面积比 M7A 的
#   米黄小块小得多 —— 实测 hack 占比只有 0.047 / 0.063 / 0.019，**够不到 MARK_MIN_RATIO=0.08**，
#   于是 pick_card 会退化成"取最左"（凑巧对，因为左卡恰好有标）。
#   因此 mark 判定改为两级：① 圆形黄书模板匹配（badges.badge_score_in_rect）② HSV 占比兜底。
#   两级的实现都在本文件 mark_tier()，badges.py 只是底层模板匹配原语（登记表允许名单）。

CHOICE_TITLES = ("请选择奇物", "请选择祝福", "请选择方程", "请选择奇迹",
                 "选择奇物", "选择祝福", "选择方程", "选择奇迹",
                 "选择你的奇迹", "选择惊世奇迹", "愿力满盈")

#: 黄标颜色（HSV，1080/4K 通用）。来源：M7A 三张角标模板实测中位值 H20 S87 V240。
MARK_H = (14, 26)
MARK_S = (65, 115)
MARK_V_MIN = 165
#: 卡片右上角取样区（相对卡片：x 78%~100%，y 0%~16%）
#: ★ 2026-11-29 14:0x 作者指出"最左边这个祝福的右上角就有个绿标"后重标定：
#:   旧值 (0.55,0,0.45,0.32) 取样区偏大偏下，抓到的是卡面插画而不是角标；
#:   实测绿标中心在卡片内相对 (0.883, 0.068) ⇒ 收窄到右上角小块。
MARK_ROI = (0.83, 0.00, 0.17, 0.12)
#: 黄标判定：米黄像素在取样区里的占比 ≥ 该值
MARK_MIN_RATIO = 0.08
#: 绿标颜色（HSV）—— 来源：2026-11-29 实机截图实测中位值 H=87 S=97 V=248
GREEN_H = (55, 100)
GREEN_S = (120, 255)
GREEN_V_MIN = 150
#: 绿标判定：绿色像素在取样区里的占比 ≥ 该值
GREEN_MIN_RATIO = 0.05

#: 确认按钮位置（相对画面；实测 选择奇物/选择祝福 都在 (0.885, 0.90) 附近）
CONFIRM_XY = (0.885, 0.898)

#: 三张卡的中心 x（相对画面宽）—— ★ 2026-11-29 14:0x 按实机截图重标定
#:   实测（1600x900 截图）：卡1 x 228~578、卡2 635~985、卡3 1040~1390
#:   ⇒ 中心 0.251 / 0.506 / 0.759（旧值 0.183/0.500/0.817 第 1、3 张偏很多）
CARD_CX = (0.251, 0.506, 0.759)
#: 卡片取样框（相对画面）：半宽 0.110、半高 0.300（实测卡高 195~710 / 900 = 0.217~0.789）
CARD_BOX = (0.110, 0.300)
#: 卡片纵向范围（相对画面高）—— 实测 1600x900 帧：卡面 y 195~710 ⇒ 0.217~0.789
CARD_Y = (0.217, 0.789)

_ROOT = Path(__file__).resolve().parents[5]
_SAVED: set = set()


#: **参考空间 = 4K 原生**（2026-12-01 作者定案，与 runner.REF_W 一致）。
#: 铁律：`card_point()` / `confirm_point()` **只返回参考空间坐标**（与帧尺寸无关），
#: 调用方统一 `native = ref * (native_w / REF_W)` 转换，**只在一处做**。
REF_W = 3840
REF_H = 2160


def _px(bgr, xy):
    """按**当前帧**尺寸取像素点 —— 只用于"在帧上取样"（如 card_rects）。"""
    h, w = bgr.shape[:2]
    return int(xy[0] * w), int(xy[1] * h)


def px_ref(xy):
    """比例 → **参考空间(4K)** 坐标（与帧尺寸无关）。"""
    return int(round(xy[0] * REF_W)), int(round(xy[1] * REF_H))


#: ★ 2026-12-30（作者裁决 B：动态找卡框）—— 「选择你的奇迹」（愿力满盈）页是 **2 张卡**
#:   实测 4K：x 0.269..0.477 / 0.522..0.731，y 0.222..0.768（中心 cx≈0.373 / 0.627）；
#:   旧的固定三槽几何（0.251 / 0.506 / 0.759）在该页全错位 ⇒ card_point 落空（2026-12-30 01:13 实机：
#:   点 (964,839) 在左卡左缘外 68px ⇒ 没选中 ⇒ 确认禁用 ⇒ BLOCKED_NO_SELECTION）。
#:   现在按「Canny 轮廓 → 等大等间距的矩形块」动态找卡框；不成套就退回固定三槽（旧行为不变）。
_CARD_DET_W = (0.15, 0.30)      # 卡宽（占帧宽）
_CARD_DET_H = (0.35, 0.72)      # 卡高（占帧高）
_CARD_DET_GAP = (0.20, 0.30)    # 相邻卡中心间距（占帧宽）
_CARD_DET_CACHE: dict = {"obj": None, "rects": ()}


def detect_card_rects(bgr):
    """**动态找卡框**：返回按 x 排序的绝对像素框 ``[(x1,y1,x2,y2), ...]``；不成套返回 []。

    判定（防空检）：每张 ≈0.15~0.30W 宽、0.35~0.72H 高；彼此**等大**（宽差 ≤0.06W、高差 ≤0.10H）；
    相邻中心距 0.20~0.30W 且间距一致（差 ≤0.04W）；整体**对称居中**（首尾中心中点距 0.5 ≤0.06）；
    y 范围合理（顶 0.15~0.35H、底 0.70~0.88H）。1/2/3 张都接受（1 张=单卡页、2 张=奇迹页）。
    结果按 (id(bgr), shape) 缓存一次（同一帧多个调用不重复跑 Canny）。
    """
    import cv2
    import numpy as np

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return []
    h, w = bgr.shape[:2]
    if _CARD_DET_CACHE["obj"] is bgr:
        return list(_CARD_DET_CACHE["rects"])
    rects = []
    if w >= 100 and h >= 100:
        try:
            g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            best: list = []
            for lo, hi in ((50, 130), (80, 160), (35, 100)):
                e = cv2.Canny(g, lo, hi)
                e = cv2.dilate(e, np.ones((5, 5), np.uint8), iterations=1)
                cnts, _ = cv2.findContours(e, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                boxes = []
                for c in cnts:
                    x, y, bw, bh = cv2.boundingRect(c)
                    if not (_CARD_DET_W[0] * w <= bw <= _CARD_DET_W[1] * w):
                        continue
                    if not (_CARD_DET_H[0] * h <= bh <= _CARD_DET_H[1] * h):
                        continue
                    boxes.append((int(x), int(y), int(x + bw), int(y + bh)))
                if not (1 <= len(boxes) <= 3):
                    continue
                boxes.sort()
                # 去重（同框只留一个）
                uniq = []
                for b in boxes:
                    if not any(abs(b[0] - u[0]) < 0.02 * w and abs(b[2] - u[2]) < 0.02 * w for u in uniq):
                        uniq.append(b)
                if not (1 <= len(uniq) <= 3):
                    continue
                ws = [b[2] - b[0] for b in uniq]
                hs = [b[3] - b[1] for b in uniq]
                if max(ws) - min(ws) > 0.06 * w or max(hs) - min(hs) > 0.10 * h:
                    continue
                cxs = [(b[0] + b[2]) / 2.0 / w for b in uniq]
                # ★ 2026-12-30（作者：「其它 3 槽页也可能出现 2 槽甚至 1 槽」）：**不要求对称居中**，
                #   只要求相邻中心距 ≈ 0.25 的整数倍（边距=槽距 0.25W；标准三槽 0.251/0.506/0.759
                #   相邻 0.25、跨一张 0.50；奇迹 2 卡 0.373/0.627 间距 0.253）⇒ 1/2/3 张任意摆位都认。
                if len(cxs) >= 2:
                    gaps = [cxs[i + 1] - cxs[i] for i in range(len(cxs) - 1)]
                    if any(not any(abs(gp - 0.25 * k) <= 0.045 for k in (1, 2)) for gp in gaps):
                        continue
                elif abs(cxs[0] - 0.5) > 0.08:
                    continue        # 单卡：须在画面中部（标准槽 1 = 0.506 / 居中 0.5）
                yt = min(b[1] for b in uniq) / h
                yb = max(b[3] for b in uniq) / h
                if not (0.15 <= yt <= 0.35 and 0.70 <= yb <= 0.88):
                    continue
                # ★ 2026-12-30：同一帧多组 Canny 参数取**卡最多**的那组（较弱的阈值会漏掉一张卡，
                #   如 3 卡页在 (50,130) 只检出 2 张）⇒ 取 max，而不是第一个通过的。
                if len(uniq) > len(best):
                    best = [tuple(int(v) for v in b) for b in uniq]
            rects = best
        except Exception:                      # noqa: BLE001
            rects = []
    _CARD_DET_CACHE["obj"] = bgr      # 持引用：id 不会复用 ⇒ 缓存不会把新帧当旧帧
    _CARD_DET_CACHE["rects"] = tuple(rects)
    return list(rects)


def _snap_to_slots(dyn, w, h):
    """动态框 → 若**中心≈某个标准槽**就用该槽的**固定几何**（已标定，防阈值漂移），
    否则用动态框本身（非标准摆位，如「选择你的奇迹」2 卡的中心 0.373/0.627）。

    返回按 x 排序的矩形列表（每张=一张实际存在的卡；下标即"第几张"）。
    """
    out = []
    for b in sorted(dyn):
        cx = (b[0] + b[2]) / 2.0 / w
        hit = None
        for i, scx in enumerate(CARD_CX):
            if abs(cx - scx) <= 0.02:
                hit = i
                break
        if hit is not None:
            out.append((int((CARD_CX[hit] - CARD_BOX[0]) * w), int(CARD_Y[0] * h),
                        int((CARD_CX[hit] + CARD_BOX[0]) * w), int(CARD_Y[1] * h)))
        else:
            out.append(tuple(int(v) for v in b))
    return out


def _dynamic_rects(bgr):
    """动态找框 + 槽位对齐 —— 找到「这一页实际有几张卡、在哪」就返回这些卡框；

    找不到（不成套 / 检测失败）返回 [] ⇒ 调用方退回固定三槽 + 槽位内容判据（旧行为）。
    ★ 2026-12-30（作者：「其它 3 槽页也可能出现 2 槽甚至 1 槽」）：不按页型/对称性限定 ——
      只要本次检出 1/2/3 张等大等间距的卡就用它（标准槽位处吸附到固定几何）。
    """
    dyn = detect_card_rects(bgr)
    if not dyn:
        return []
    h, w = bgr.shape[:2]
    return _snap_to_slots(dyn, w, h)


def card_rects(bgr):
    """卡片矩形（绝对像素，按 x 排序）：**动态找卡框**优先（1~3 张都行）；找不到退回固定三槽。"""
    dyn = _dynamic_rects(bgr)
    if dyn:
        return dyn
    h, w = bgr.shape[:2]
    out = []
    for cx in CARD_CX:
        bw, bh = CARD_BOX
        # ★ 2026-11-29 14:1x 画框核对后修正：原来 y 写死 0.30h~0.90h，
        #   而实际卡面是 0.217h~0.789h ⇒ 右上角绿标(y≈0.256h)落在框外、永远测不到。
        out.append((int((cx - bw) * w), int(CARD_Y[0] * h),
                    int((cx + bw) * w), int(CARD_Y[1] * h)))
    return out


def mark_ratio(bgr, rect) -> float:
    """卡片右上角里**米黄色标**的像素占比（0~1）。"""
    import cv2

    x1, y1, x2, y2 = rect
    cw, ch = x2 - x1, y2 - y1
    rx1 = x1 + int(MARK_ROI[0] * cw)
    ry1 = y1 + int(MARK_ROI[1] * ch)
    rx2 = rx1 + int(MARK_ROI[2] * cw)
    ry2 = ry1 + int(MARK_ROI[3] * ch)
    crop = bgr[max(0, ry1):ry2, max(0, rx1):rx2]
    if crop.size == 0:
        return 0.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (MARK_H[0], MARK_S[0], MARK_V_MIN),
                    (MARK_H[1], MARK_S[1], 255))
    return float(m.sum()) / (255.0 * m.size)


def green_ratio(bgr, rect) -> float:
    """卡片右上角里**绿色标**的像素占比（0~1）。

    作者 2026-11-29：「最左边这个祝福的右上角就有个绿标」——
    实测 HSV 中位 H=87 S=97 V=248，与黄标（H20 S87 V240）明显不同。
    """
    import cv2

    x1, y1, x2, y2 = rect
    cw, ch = x2 - x1, y2 - y1
    rx1 = x1 + int(MARK_ROI[0] * cw)
    ry1 = y1 + int(MARK_ROI[1] * ch)
    rx2 = rx1 + int(MARK_ROI[2] * cw)
    ry2 = ry1 + int(MARK_ROI[3] * ch)
    crop = bgr[max(0, ry1):ry2, max(0, rx1):rx2]
    if crop.size == 0:
        return 0.0
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (GREEN_H[0], GREEN_S[0], GREEN_V_MIN),
                    (GREEN_H[1], GREEN_S[1], 255))
    return float(m.sum()) / (255.0 * m.size)


#: 卡片"被选中"判据：边框亮像素占比（实测 选中卡 0.56 / 未选中 0.03~0.05）
BORDER_BRIGHT_RATIO = 0.25
#: 边框取样厚度（像素；1080 与 4K 都够用）
BORDER_THICK = 4


def border_bright_ratio(bgr, rect, thick: int = BORDER_THICK) -> float:
    """卡片**四边外框**的亮像素占比 —— 用来判断"这张卡是否已被选中"。

    ★ 2026-11-29 14:2x（作者：还可以和绿色边框结合起来看）：
      实测（1600x900 真帧）选中卡边框亮度均值 171、亮像素占比 0.56；
      未选中 49~55、占比 0.03~0.05 ⇒ 阈值 0.25 分离度充足。
      这是"点击是否生效"的**合法可观测后置条件**（不是靠"已展开"那种状态标签反推）。
    """
    import cv2

    x1, y1, x2, y2 = rect
    strips = (bgr[y1:y1 + thick, x1:x2], bgr[y2 - thick:y2, x1:x2],
              bgr[y1:y2, x1:x1 + thick], bgr[y1:y2, x2 - thick:x2])
    vals = []
    for st in strips:
        if st.size == 0:
            continue
        v = cv2.cvtColor(st, cv2.COLOR_BGR2HSV)[:, :, 2]
        vals.append(float((v > 170).mean()))
    return sum(vals) / len(vals) if vals else 0.0


def selected_index(bgr) -> int | None:
    """挑出「看起来被选中」的那张卡（**判据未标定，禁止用于阻断**）。

    ★ 2026-12-10 实测：本函数依赖的「边框亮度占比」**不可跨屏/跨分辨率复用** ——
      未选中帧 0.75、另一屏 0.00，方向相反；2026-11-29 的标定是 1600×900 的另一屏。
      现在只用于日志记录；判定「选中并生效」请用语义验证（界面是否离开 choice）。
    """
    """当前被选中的卡片下标（边框够亮的那张）；都没选中返回 None。"""
    for i, r in enumerate(card_rects(bgr)):
        if border_bright_ratio(bgr, r) >= BORDER_BRIGHT_RATIO:
            return i
    return None


#: ★ 2026-12-22（run55 实机诊断后更正，作者裁决）：**真正选中 = 白色亮边框**；
#:   **青色边框不是选中**（run53/run54 那次把青色当选中标错了 —— run55 因此「以为已选中、
#:   点卡 0 次」，点确认一直无效、卡在选择页 13 分钟）。
#:   同一页、我们的两次点击前后的真帧（tests/data/20261222-1850/1851_choice_bless_*.png）量过：
#:     点卡前（青色在第 1 张）：白边占比 0.00/0.00/0.00，确认按钮 V≈43（灰、禁用）→ 没选中；
#:     点第 2 张后：白边占比 0.00/**0.25**/0.00，确认按钮 V≈164（亮白、可点）；**青色仍留在第 1 张**；
#:   4K 未选中帧（run55 0134、20261210-150926）白边也都是 0.00。
#:   ⚠️ 「惊世奇迹/愿力满盈」页三张卡自带白边（4K 0.12~0.18）⇒ 该页读不出选中（白边判据不适用），
#:     ``white_frame_page()`` 返回 False，调用方退回「点一次卡就确认」。
#:   注意：它只用来做「点卡 → 验选中 → 没选中再点」的闭环（作者 2026-12-22 裁决），
#:   **成功与否仍只看界面是否离开 choice**（语义验证，见 ui_flow.pick_choice）。
SELECT_WHITE_V = 200
SELECT_WHITE_S = 45
SELECT_WHITE_MIN = 0.12
SELECT_WHITE_THICK_FRAC = 0.012
#: ★ 2026-12-23（作者：「你确认一下，是否真的选卡了」）：白框**并不总贴着 card_rects 的外沿** ——
#:   run59 12:03:33 的 4K 帧（f_120333_96：第 1 张有白框 + 确认 V≈225）里白框在框内缩进 14~21px，
#:   旧口径只采「外沿 10px 的细条」⇒ 白边占比只测到 0.028（<0.12）⇒ selected_card_index=None
#:   ⇒ 日志「点卡后白框=无⇒再点一次」→ 同一张卡连点 3 次（奇偶碰运气）。而 12:01:09 的方程页同判据
#:   测到 0.206 是通的 ⇒ 判据不稳定。现在每条边在「外沿 → 内缩 band」的带里逐条找、取该边最大值。
SELECT_WHITE_SEARCH_FRAC = 0.035


def selected_border_ratio(bgr, rect, thick: int = 0) -> float:
    """卡片四边「白色选中边」像素占比（0~1）。

    ★ 2026-12-23：每条边在 0..``SELECT_WHITE_SEARCH_FRAC``×卡宽 的内缩带里逐条采样、取该边最大占比，
      再四边平均 —— 白框可能比 card_rects 框缩进十几像素（4K 实测 14~21px），只采外沿会漏。
    """
    import cv2

    x1, y1, x2, y2 = rect
    cw = x2 - x1
    t = thick or max(3, int(cw * SELECT_WHITE_THICK_FRAC))
    band = max(t, int(cw * SELECT_WHITE_SEARCH_FRAC))
    step = max(1, t // 2)
    vals = []
    for side in ("top", "bottom", "left", "right"):
        best = 0.0
        for off in range(0, max(1, band - t + 1), step):
            if side == "top":
                st = bgr[y1 + off:y1 + off + t, x1:x2]
            elif side == "bottom":
                st = bgr[y2 - off - t:y2 - off, x1:x2]
            elif side == "left":
                st = bgr[y1:y2, x1 + off:x1 + off + t]
            else:
                st = bgr[y1:y2, x2 - off - t:x2 - off]
            if st.size == 0:
                continue
            hsv = cv2.cvtColor(st, cv2.COLOR_BGR2HSV)
            m = cv2.inRange(hsv, (0, 0, SELECT_WHITE_V), (180, SELECT_WHITE_S, 255))
            best = max(best, float((m > 0).mean()))
        vals.append(best)
    return sum(vals) / len(vals) if vals else 0.0


def white_frame_page(bgr) -> bool:
    """这一页的「选中」是否表现为白色亮边框。

    三张卡里成片带白边（≥2 张过线）⇒ 是「惊世奇迹/愿力满盈」那种自带白框的页 ⇒
    白边判据读不出选中，返回 False（调用方应退回「点一次卡就确认」，不要反复点）。
    """
    hits = sum(1 for r in card_rects(bgr) if selected_border_ratio(bgr, r) >= SELECT_WHITE_MIN)
    return hits <= 1


def selected_card_index(bgr) -> int | None:
    """**标定过的**「选中卡」判据：白色选中边框落在第几张卡；没选中/读不出返回 None。

    判据来源见 ``SELECT_WHITE_V`` 的注释（run55 诊断前后帧标定，**不是** run53/54 的青色）。
    恰好一张卡过线才算选中；0 张 = 没选中，≥2 张 = 奇迹页（读不出）。
    """
    hits = [i for i, r in enumerate(card_rects(bgr))
            if selected_border_ratio(bgr, r) >= SELECT_WHITE_MIN]
    if len(hits) != 1:
        return None
    return hits[0]


def _count_pips_in_band(bgr, rect, frac: float) -> int:
    """在卡片 ``frac`` 高度处取一条带，数「同行、等大、小方块」的个数。"""
    import cv2
    import numpy as np

    x1, y1, x2, y2 = rect
    cw, ch = x2 - x1, y2 - y1
    y0 = y1 + int(frac * ch)
    band = bgr[y0:y0 + int(0.075 * ch), x1 + int(0.18 * cw):x1 + int(0.82 * cw)]
    if band.size == 0:
        return 0
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, 210), (180, 60, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes = []
    for c in cnts:
        x, y, w0, h0 = cv2.boundingRect(c)
        if h0 < 5 or w0 < 5 or cv2.contourArea(c) < 10:
            continue
        if not (0.55 <= w0 / max(1, h0) <= 1.8):      # 近似正方，排除细长条
            continue
        if w0 > 0.10 * cw:                             # 太大 ⇒ 图标/文字，不是星
            continue
        boxes.append((x, y, w0, h0))
    if not (1 <= len(boxes) <= 5):
        return 0
    hs = sorted(b[3] for b in boxes)
    med = hs[len(hs) // 2]
    if any(not (0.6 * med <= b[3] <= 1.6 * med) for b in boxes):
        return 0
    ys = [b[1] for b in boxes]
    if max(ys) - min(ys) > 0.35 * med:                 # 必须在同一行
        return 0
    return len(boxes)


#: 星级行可能出现在卡片高度的这些位置（奇物/祝福 ≈0.28~0.33；惊世奇迹 ≈0.42~0.46）
STAR_BANDS = (0.28, 0.33, 0.38, 0.42, 0.46)


def star_score(bgr, rect) -> int:
    """卡片星级：**同行等大小方块**的个数（1~5）；认不出返回 0。

    ★ 2026-12-09 实机修正：旧实现固定取 0.28~0.38 那条带。
      在「选择惊世奇迹」屏，这条带落在**图标面板**上（白色面具图案），
      于是「镜头面具·终/序」两张都是 4 个方块，却被读成 2 和 3 ⇒
      按「星级高优先」会选错卡。
      现在改成**多带扫描** + 只认同行、等大、近似正方的小方块；
      第一个像星行的带即为答案，都不像则返回 0（宁可不知道，也不瞎猜）。
    """
    for frac in STAR_BANDS:
        n = _count_pips_in_band(bgr, rect, frac)
        if n:
            return n
    return 0



BADGE_TEMPLATE_MIN = 0.90      # 圆形黄书模板分阈值（实机正样本 1.00 / 负样本不命中）
MARK_TIER_TEMPLATE = 2         # 等级 2：圆形黄书标（4.7 惊世奇迹/图鉴标）
MARK_TIER_HSV = 1              # 等级 1：HSV 米黄占比标（M7A 那种小块）


_BADGE_CACHE: dict = {}


def _badge_score_in_rect(bgr, rect) -> float:
    """这张卡右上角的圆形黄书标得分（0 = 没有）。

    对 4K 整帧做一次模板扫描（``badges.find_badges``），把命中圆心归到卡片 ROI 上。
    同一帧（按数组指针识别）只扫一次 —— pick_card 要问三张卡，别重复扫三遍。
    """
    try:
        from sr_od.app.div_uni.m7a_port import badges as _badges
    except Exception:  # noqa: BLE001
        return 0.0
    try:
        key = (bgr.__array_interface__["data"][0], bgr.shape)
    except Exception:  # noqa: BLE001
        key = None
    hits = _BADGE_CACHE.get(key) if key else None
    if hits is None:
        try:
            hits = _badges.find_badges(bgr)
        except Exception:  # noqa: BLE001
            hits = []
        if key:
            _BADGE_CACHE.clear()          # 只留当前帧，避免无限增长
            _BADGE_CACHE[key] = hits

    # 卡片右上角 ROI（与 MARK_ROI 同口径）
    x1, y1, x2, y2 = rect
    w, h = x2 - x1, y2 - y1
    rx1 = x1 + int(w * MARK_ROI[0])
    ry1 = y1 + int(h * MARK_ROI[1])
    rx2 = x1 + int(w * (MARK_ROI[0] + MARK_ROI[2]))
    ry2 = y1 + int(h * (MARK_ROI[1] + MARK_ROI[3]))
    best = 0.0
    for cx, cy, s in hits:
        if rx1 <= cx <= rx2 and ry1 <= cy <= ry2:
            best = max(best, s)
    return best


def mark_tier(bgr, rect) -> tuple[int, float, str]:
    """判这张卡右上角有没有「图鉴未收集」标 —— **唯一实现**（2026-12-09）。

    返回 ``(等级, 分数, 依据)``：

    * ``2`` 圆形黄书模板命中（分数 = 模板匹配分，≥ ``BADGE_TEMPLATE_MIN``）
    * ``1`` HSV 米黄占比命中（分数 = 占比，≥ ``MARK_MIN_RATIO``）
    * ``0`` 无标（分数 = 占比，仅作参考）

    为什么两级：4.7 的圆标黄像素太少（实测 0.047~0.063），单靠占比会被判成"无标"；
    而老版米黄小块在模板里匹配不上。两者取"先模板后占比"，兼容新旧两种标记。
    """
    score = _badge_score_in_rect(bgr, rect)
    if score >= BADGE_TEMPLATE_MIN:
        return MARK_TIER_TEMPLATE, score, "circle_template"
    ratio = mark_ratio(bgr, rect)
    if ratio >= MARK_MIN_RATIO:
        return MARK_TIER_HSV, ratio, "hsv_ratio"
    return 0, max(ratio, score), "none"


#: 槽位「有没有卡」判据（precondition）—— 2026-12-18 实机「选择惊世奇迹」单卡页：
#:   槽 0.251 是空背景（灰棋盘），pick_card(no_mark_leftmost) 点了空槽 ⇒ 卡没选中 ⇒ 确认灰 ⇒ BLOCKED。
#:   实测（4K 帧）：空槽 mean=195 / 暗像素 0.0 / 饱和 5~10；有卡 mean=70~167 / 暗 0.039~0.62 / 饱和 17~96。
CARD_PRESENT_GRAY_MAX = 185.0
CARD_PRESENT_DARK_MIN = 0.01
CARD_PRESENT_SAT_MIN = 25.0


def slot_has_card(bgr, idx) -> bool:
    """第 idx 个卡位里**真的有卡**吗（只读帧；空槽=背景）。

    ★ 2026-12-30（动态找卡框）：动态检出的框**就是卡**（idx 在范围内即 True）；
      只有动态找框不成套（退回固定三槽）时才做旧的「槽位内容」判据。
    """
    import cv2

    dyn = _dynamic_rects(bgr)
    if dyn:
        return 0 <= idx < len(dyn)
    rects = card_rects(bgr)
    if not (0 <= idx < len(rects)):
        return False
    x1, y1, x2, y2 = rects[idx]
    sub = bgr[y1:y2, x1:x2]
    if sub.size == 0:
        return False
    g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    if float(g.mean()) < CARD_PRESENT_GRAY_MAX:
        return True
    if float((g < 90).mean()) > CARD_PRESENT_DARK_MIN:
        return True
    s = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)[:, :, 1]
    return float(s.mean()) > CARD_PRESENT_SAT_MIN


def present_slots(bgr) -> list:
    """哪些卡位里真的有卡（动态：0..n-1；退回固定三槽：按槽位内容判）。

    ★ 2026-12-30（动态找卡框）：单卡页 ⇒ [0]（框就是那张卡）、奇迹 2 卡页 ⇒ [0,1]、三卡页 ⇒ [0,1,2]。
      （旧口径是「槽位号」：单卡页 [1]；现在下标=动态框下标，调用方一律用 card_point(bgr, idx) 取点。）
    """
    dyn = _dynamic_rects(bgr)
    if dyn:
        return list(range(len(dyn)))
    return [i for i in range(len(CARD_CX)) if slot_has_card(bgr, i)]

def pick_card(bgr):
    """按作者定的优先级挑卡，返回 ``(index, info)``。

    优先级：黄标 > （绿标：暂无素材，占位） > 无标   ← **分层，不是加权**
            黄标的并列：取最左（作者 2026-12-09 裁定；图鉴目标与星级无关）
            绿标的并列：星级高优先，再取最左
    """
    rects = card_rects(bgr)
    present = present_slots(bgr)   # ★ precondition：只看真的放了卡的槽位
    info = []
    for i, r in enumerate(rects):
        if i not in present:
            info.append({"idx": i, "present": False, "mark": 0.0, "mark_tier": 0,
                         "mark_how": "no_card", "green": 0.0, "star": 0})
            continue
        tier, mscore, how = mark_tier(bgr, r)
        info.append({"idx": i, "present": True,
                     "mark": round(mscore, 4),
                     "mark_tier": tier,
                     "mark_how": how,
                     "green": round(green_ratio(bgr, r), 4),
                     "star": star_score(bgr, r)})
    if not present:
        return 0, {"rule": "no_card_present", "detail": info}
    # ① 黄标（图鉴未收集）：等级高的先；同级里**取最左**（★ 2026-12-09 作者裁定）
    #   为什么同级不看星级：作者的目标是「开图鉴」，星级与"见没见过"无关；
    #   且 star_score 在「选择惊世奇迹」屏实测不准（两张都是 4 个方块，却读成 2 / 3）——
    #   实机帧 full_20261209-073813.png 上因此选错成中间卡。
    #   注意：这里**不是加权**，是分层取 —— 只要有一张带标，就绝不会选到无标的卡。
    marked = [it for it in info if it["mark_tier"] > 0]
    if marked:
        marked.sort(key=lambda it: (-it["mark_tier"], it["idx"]))
        return marked[0]["idx"], {"rule": "yellow_mark", "detail": info}
    # ② 绿标（作者 2026-11-29 指出：最左卡右上角那个绿圆标）
    greens = [it for it in info if it["green"] >= GREEN_MIN_RATIO]
    if greens:
        greens.sort(key=lambda it: (-it["star"], it["idx"]))
        return greens[0]["idx"], {"rule": "green_mark", "detail": info}
    # ③ 无标 ⇒ 取最左（与 M7A 的兜底一致）；**只在有卡的槽里取**
    return present[0], {"rule": "no_mark_leftmost", "detail": info}


#: 采样目录（每次遇到选择页存一张整屏，供以后标定星级/标记；同类每会话只存一张）
SAMPLE_DIR = Path(__file__).resolve().parents[6] / "debug_shots" / "choice_samples"
_SAMPLED: set[str] = set()


def sample_choice_frame(bgr, kind: str = "choice", force: bool = False) -> Path | None:
    """把整屏帧存到 ``debug_shots/choice_samples/<kind>_<时间>.jpg``。

    目的：**收集真帧**。2026-12-09 修星级判据时发现仓库里没有奇物/祝福的整屏样本，
    只能靠猜 —— 以后每次遇到选择页自动留一张，下次就有据可依。

    :param kind: 选择页类型（bless/curio/equation/miracle…），决定文件名前缀
    :param force: True 时忽略"本会话已存过"的去重
    """
    import time as _t

    import cv2

    key = f"{kind}"
    if not force and key in _SAMPLED:
        return None
    _SAMPLED.add(key)
    try:
        SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
        p = SAMPLE_DIR / f"{kind}_{_t.strftime('%Y%m%d-%H%M%S')}.jpg"
        cv2.imwrite(str(p), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        return p
    except Exception:                                     # noqa: BLE001
        return None


def confirm_point(bgr=None):
    """「确认」按钮的**参考空间(4K)** 坐标。"""
    return px_ref(CONFIRM_XY)


#: 点击卡片时用的**框内高度比例**：0.30 = 卡片图案区（实测点这里才会选中卡片）。
#   ★ 2026-12-10 23:16 实机：原来用全局 y=0.52（卡片描述文字区），
#     点了卡片不变亮、`selected_index()` 仍返回 None，下一句却照样点「确认」⇒ 谎报成功。
CARD_IMG_Y = 0.30


def card_point(bgr, idx):
    """第 idx 张卡的**点击点**（参考空间 4K）。

    取自 `card_rects()` 的框：x=框中心，y=框内 CARD_IMG_Y 处（图案区，实测才会选中）。
    """
    rects = card_rects(bgr)
    if not (0 <= idx < len(rects)):
        return px_ref((CARD_CX[idx], CARD_IMG_Y))
    x1, y1, x2, y2 = rects[idx]
    h, w = bgr.shape[:2]
    cx = (x1 + x2) / 2.0
    cy = y1 + (y2 - y1) * CARD_IMG_Y
    return int(round(cx * REF_W / w)), int(round(cy * REF_H / h))


def save_reference(bgr, tag: str = "mark") -> Path | None:
    """把当前帧存成参考素材（作者要求：遇到带标卡让脚本自己截一张）。

    去重：同一 (tag, 帧宽, 帧高) 只存一次，避免刷屏。
    """
    import cv2

    key = (tag, bgr.shape[1], bgr.shape[0])
    if key in _SAVED:
        return None
    out_dir = _ROOT / "debug" / "marks"
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{tag}_{bgr.shape[1]}x{bgr.shape[0]}_{time.strftime('%Y%m%d-%H%M%S')}.png"
    cv2.imwrite(str(p), bgr)
    _SAVED.add(key)
    return p


# ── ★ 2026-12-29（作者「不同界面的确认键素材采集一下，适配进不同界面的状态机」）──────────────
#   素材：tests/data/choice_confirm/（8 张确认键裁片）：
#     · 白框族（选择祝福 / 选择奇物）  未选中 0.02 | 选中 0.75~0.94（亮白）
#     · 黄绿族（愿力满盈·选择你的奇迹 / 选择惊世奇迹） 未选中 0.10 | 选中 0.93~0.98（黄绿）
#   「亮像素(V>150) 占比」一档就分开两族两态 ⇒ 确认键可用(选中) ⇔ 占比 ≥ 0.50。
#   用途：惊世奇迹/愿力满盈 页白框判据读不出 ⇒ 改用「确认键亮不亮」判有没有选中。
CONFIRM_ON_V = 150
CONFIRM_ON_FRAC = 0.50
#: 确认键 ROI 半宽/半高（占帧宽/高的比例；4K 实测 620×115）
CONFIRM_BOX_HW = 0.081
CONFIRM_BOX_HH = 0.027


def confirm_enabled_roi(roi) -> bool | None:
    """确认键**裁片**是否可用：亮像素(V>150)占比 ≥ 0.5 ⇒ True（亮白/黄绿）；否则 False。"""
    import cv2

    if roi is None or getattr(roi, "size", 0) == 0:
        return None
    v = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 2]
    return bool((v > CONFIRM_ON_V).mean() >= CONFIRM_ON_FRAC)


def confirm_enabled_at(bgr, cx: float, cy: float) -> bool | None:
    """按「确认」文字中心 (cx, cy)（像素）抠一个按钮大小的 ROI → `confirm_enabled_roi`。"""
    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    hw = int(w * CONFIRM_BOX_HW)
    hh = int(h * CONFIRM_BOX_HH)
    x0 = max(0, int(cx) - hw)
    x1 = min(w, int(cx) + hw)
    y0 = max(0, int(cy) - hh)
    y1 = min(h, int(cy) + hh)
    if x1 <= x0 or y1 <= y0:
        return None
    return confirm_enabled_roi(bgr[y0:y1, x0:x1])


def main() -> int:
    """命令行自测：拿一张选择页帧，打印三张卡的黄标占比/星级与最终选择。"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                    # noqa: BLE001
            pass
    import cv2
    import numpy as np

    path = sys.argv[1] if len(sys.argv) > 1 else str(_ROOT / "debug/shots/choice_curio.png")
    img = cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        print(f"  ✗ 读不到 {path}")
        return 2
    idx, info = pick_card(img)
    print(f"  帧 {img.shape[1]}x{img.shape[0]}")
    for it in info["detail"]:
        print(f"    卡{it['idx'] + 1}: 黄标占比={it['mark']:.3f}  星={it['star']}")
    print(f"  ⇒ 选择卡{idx + 1}（规则 {info['rule']}），点卡 {card_point(img, idx)}，确认 {confirm_point(img)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
