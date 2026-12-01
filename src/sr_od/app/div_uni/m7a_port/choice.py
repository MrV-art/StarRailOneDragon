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

import sys
import time
from pathlib import Path

#: 选择页标题关键词（OCR 到任一即认为是选择页）
# ★ 2026-12-01 实机补两种措辞（作者裁定 A）：
#   过门后的奇迹选择页标题是「**选择你的奇迹**」（多一个"你的"，旧表没匹配上 ⇒ 判 unknown）；
#   同页左上还有「**愿力满盈**」，也一并认。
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


def card_rects(bgr):
    """三张卡的矩形（相对画面的比例）→ 绝对像素 ``[(x1,y1,x2,y2), ...]``。"""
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
    """当前被选中的卡片下标（边框够亮的那张）；都没选中返回 None。"""
    for i, r in enumerate(card_rects(bgr)):
        if border_bright_ratio(bgr, r) >= BORDER_BRIGHT_RATIO:
            return i
    return None


def star_score(bgr, rect) -> int:
    """粗判卡片星级：标题上方一排小星的数量（2★ 卡有 2 颗，1★ 有 1 颗）。

    做法：在卡片中上部取一条横带，数"亮（V≥215）且低饱和"的连通块个数。
    """
    import cv2
    import numpy as np

    x1, y1, x2, y2 = rect
    cw, ch = x2 - x1, y2 - y1
    band = bgr[y1 + int(0.28 * ch):y1 + int(0.38 * ch), x1 + int(0.25 * cw):x1 + int(0.75 * cw)]
    if band.size == 0:
        return 0
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, 215), (180, 45, 255))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    n = 0
    for c in cnts:
        if cv2.contourArea(c) < 6:
            continue
        x, y, w0, h0 = cv2.boundingRect(c)
        if 0.4 <= w0 / max(1, h0) <= 2.5 and w0 >= 3:
            n += 1
    return n


def pick_card(bgr):
    """按作者定的优先级挑卡，返回 ``(index, info)``。

    优先级：黄标 > （绿标：暂无素材，占位） > 无标
            并列时：星级高优先；星级相同取最左。
    """
    rects = card_rects(bgr)
    info = []
    for i, r in enumerate(rects):
        info.append({"idx": i,
                     "mark": round(mark_ratio(bgr, r), 4),
                     "green": round(green_ratio(bgr, r), 4),
                     "star": star_score(bgr, r)})
    # ① 黄标（图鉴未收集）：多个时星级高优先，再取最左
    marked = [it for it in info if it["mark"] >= MARK_MIN_RATIO]
    if marked:
        marked.sort(key=lambda it: (-it["star"], it["idx"]))
        return marked[0]["idx"], {"rule": "yellow_mark", "detail": info}
    # ② 绿标（作者 2026-11-29 指出：最左卡右上角那个绿圆标）
    greens = [it for it in info if it["green"] >= GREEN_MIN_RATIO]
    if greens:
        greens.sort(key=lambda it: (-it["star"], it["idx"]))
        return greens[0]["idx"], {"rule": "green_mark", "detail": info}
    # ③ 无标 ⇒ 取最左（与 M7A 的兜底一致）
    return 0, {"rule": "no_mark_leftmost", "detail": info}


def confirm_point(bgr=None):
    """「确认」按钮的**参考空间(4K)** 坐标。"""
    return px_ref(CONFIRM_XY)


def card_point(bgr, idx):
    """第 idx 张卡中心的**参考空间(4K)** 坐标。"""
    return px_ref((CARD_CX[idx], 0.52))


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
