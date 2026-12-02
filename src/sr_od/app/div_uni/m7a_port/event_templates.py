# -*- coding: utf-8 -*-
"""**事件检测：外壳几何 + 掩码模板确认**（作者 2026-11-30 裁定 C）

为什么不能像门那样"一张模板走天下"：门的图案固定；事件的**画心各不相同**，
但**外框是同一套**（紫色花纹边框 + 黑白锯齿边 + 硬质画架腿 + 统一 3:4 比例）。
所以这里只看外壳，不看画心：

  ① 外壳几何（与画心无关，因此**能推广到任意事件**）
        HSV 紫色掩码 → 形态学 → 轮廓 → approxPolyDP 四边 → 宽高比/面积/内部亮度筛选
  ② 掩码模板确认（把素材的画心涂黑，只匹配框套）
        OpenCV matchTemplate + mask（TM_CCORR_NORMED）在候选 ROI 上复核，排除"同样是紫色但形状不对"的误报
  ③ 直接模板匹配兜底（外壳检测漏掉时仍能命中）

坐标约定：返回 **1920 归一化空间**的框（与 runner 里 `_interact_candidates` 一致）。
实测（2026-11-30）：外壳检测在正面截图上得到 (283,243)-(482,478)，与模板匹配的 (287,234)-(481,498) 几乎重合。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[5]
TPL_DIR = ROOT / "assets" / "images" / "screen" / "divergent_universe"

#: 紫色外壳的 HSV 范围（两张素材实测：H 中位 144，p05~p95 = 135~168）
H_LO, H_HI = 135, 175
S_MIN, V_MIN = 60, 60
#: 宽高比（事件画框约 3:4；留余量给透视）
AR_LO, AR_HI = 0.55, 0.95
#: 面积下限（占整帧比例）
AREA_MIN_RATIO = 0.004


def template_paths() -> list[Path]:
    return sorted(TPL_DIR.glob("event_4k_*.png"))


_TPL_CACHE: dict[str, object] = {}
SCALES = (0.16, 0.20, 0.24, 0.29, 0.34, 0.40, 0.47, 0.55, 0.64, 0.74,
          0.85, 0.97, 1.10, 1.25)
#: 斜视角兜底的压扁档（横向），依据实测 0.7 命中
OBLIQUE_SQUASH = (0.75, 0.60)
#: 斜视角兜底的缩放档
OBLIQUE_SCALES = (0.60, 0.50)


def _load(path: Path, flag: int):
    import cv2
    import numpy as np

    key = f"{path}:{flag}"
    got = _TPL_CACHE.get(key)
    if got is None:
        img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flag)
        if img is None:
            return None
        _TPL_CACHE[key] = img
        got = img
    return got


def _frame_scale(w: int) -> float:
    """4K 帧 → 1920 空间的缩放比。"""
    return w / 1920.0


# ----------------------------------------------------------------------------- ① 外壳
def shell_boxes(bgr) -> list[tuple]:
    """外壳几何检测，返回 1920 空间的框（不含画心信息，故对任意事件成立）。"""
    import cv2
    import numpy as np

    if bgr is None:
        return []
    k = _frame_scale(bgr.shape[1])
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([H_LO, S_MIN, V_MIN]), np.array([H_HI, 255, 255]))
    kk = np.ones((9, 9), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kk, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kk, iterations=1)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    H, W = bgr.shape[:2]
    out = []
    for c in cnts:
        if cv2.contourArea(c) < W * H * AREA_MIN_RATIO:
            continue
        peri = cv2.arcLength(c, True)
        quad = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(quad) != 4:
            continue
        x, y, w, h = cv2.boundingRect(quad)
        if h <= 0 or w <= 0:
            continue
        ar = w / float(h)
        if not (AR_LO <= ar <= AR_HI):
            continue
        inner = bgr[y + int(h * 0.15): y + int(h * 0.85), x + int(w * 0.15): x + int(w * 0.85)]
        if inner.size == 0 or inner.reshape(-1, 3).mean() < 40:
            continue
        out.append(((x / k, y / k), ((x + w) / k, (y + h) / k)))
    return out


# ----------------------------------------------------------------------------- ② 掩码模板
def _shell_template(path: Path, inner: float = 0.70):
    """把素材的画心涂黑，只留"框套"，返回 (彩图, 掩码)。"""
    import cv2
    import numpy as np

    img = _load(path, cv2.IMREAD_COLOR)
    if img is None:
        return None, None
    h, w = img.shape[:2]
    tpl = img.copy()
    mask = np.full((h, w), 255, np.uint8)
    x0, x1 = int(w * (1 - inner) / 2), int(w * (1 + inner) / 2)
    y0, y1 = int(h * (1 - inner) / 2), int(h * (1 + inner) / 2)
    tpl[y0:y1, x0:x1] = 0             # 画心涂黑
    mask[y0:y1, x0:x1] = 0            # 画心不参与匹配
    return tpl, mask


def confirm_by_shell_template(bgr, box, min_score: float = 0.45) -> float:
    """用"框套模板"在候选 ROI 上复核，返回最高分（0~1）。"""
    import cv2

    if bgr is None:
        return 0.0
    k = _frame_scale(bgr.shape[1])
    (x1, y1), (x2, y2) = box
    X1, Y1, X2, Y2 = int(x1 * k), int(y1 * k), int(x2 * k), int(y2 * k)
    pad_x = int((X2 - X1) * 0.25)
    pad_y = int((Y2 - Y1) * 0.25)
    rx0, ry0 = max(0, X1 - pad_x), max(0, Y1 - pad_y)
    rx1 = min(bgr.shape[1], X2 + pad_x)
    ry1 = min(bgr.shape[0], Y2 + pad_y)
    roi = bgr[ry0:ry1, rx0:rx1]
    if roi.size == 0:
        return 0.0
    roi_g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    best = 0.0
    for p in template_paths():
        tpl, mask = _shell_template(p)
        if tpl is None:
            continue
        tpl_g = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        for s in (0.85, 0.95, 1.05, 1.15):
            w = int((X2 - X1) * s)
            h = int((Y2 - Y1) * s)
            if w < 40 or h < 40 or w >= roi_g.shape[1] or h >= roi_g.shape[0]:
                continue
            t = cv2.resize(tpl_g, (w, h), interpolation=cv2.INTER_AREA)
            m = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
            try:
                res = cv2.matchTemplate(roi_g, t, cv2.TM_CCORR_NORMED, mask=m)
            except cv2.error:
                continue
            _mn, mx, _ml, _loc = cv2.minMaxLoc(res)
            best = max(best, float(mx))
    return best


# ----------------------------------------------------------------------------- ③ 直接模板
def direct_template_boxes(bgr, min_score: float = 0.62, max_hits: int = 3) -> list[tuple]:
    """原始"整图模板匹配"（外壳漏检时兜底），返回 1920 空间框。"""
    import cv2

    if bgr is None:
        return []
    paths = template_paths()
    if not paths:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    H, W = gray.shape[:2]
    q = 4
    small = cv2.resize(gray, (W // q, H // q), interpolation=cv2.INTER_AREA)
    coarse = []
    for p in paths:
        tg = _load(p, cv2.IMREAD_GRAYSCALE)
        if tg is None:
            continue
        for s in SCALES:
            w, h = int(tg.shape[1] * s / q), int(tg.shape[0] * s / q)
            if w < 24 or h < 24 or w >= small.shape[1] or h >= small.shape[0]:
                continue
            tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(small, tt, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            coarse.append((float(mx), p, s, loc, tg))
    coarse.sort(key=lambda t: -t[0])
    hits, used = [], []
    for score0, p, s0, loc, tg in coarse:
        if len(hits) >= max_hits:
            break
        cx, cy = loc[0] * q, loc[1] * q
        if any(abs(cx - ux) < 120 and abs(cy - uy) < 120 for ux, uy in used):
            continue
        pad = max(80, int(tg.shape[1] * s0 * 0.30))
        x0, y0 = max(0, cx - pad), max(0, cy - pad)
        x1 = min(W, cx + int(tg.shape[1] * s0) + pad)
        y1 = min(H, cy + int(tg.shape[0] * s0) + pad)
        roi = gray[y0:y1, x0:x1]
        best = (0.0, None)
        for k in (-0.06, -0.03, 0.0, 0.03, 0.06):
            s = s0 + k
            if s <= 0.1:
                continue
            w, h = int(tg.shape[1] * s), int(tg.shape[0] * s)
            if w < 40 or h < 40 or w >= roi.shape[1] or h >= roi.shape[0]:
                continue
            tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(roi, tt, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc2 = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), (x0 + loc2[0], y0 + loc2[1], w, h))
        if best[1] is None or best[0] < min_score:
            continue
        x, y, w, h = best[1]
        used.append((cx, cy))
        k = _frame_scale(W)
        hits.append(((x / k, y / k), ((x + w) / k, (y + h) / k)))
    if hits:
        return hits
    # ★ 常规档全灭 ⇒ 试斜视角（模板横向压扁），避免"斜着看就检不到"
    return _oblique_template_boxes(bgr, min_score=0.55, max_hits=max_hits)


# ----------------------------------------------------------------------------- 合并入口
def find_event_boxes(bgr, min_shell_score: float = 0.45,
                     kind: str | None = None) -> list[tuple]:
    """**唯一入口**：YOLO（divergent.onnx, door+event）为主 → 紫色壳模板兜底 → 颜色校验。

    2026-12-02 换主检测器（作者裁定）：
      · 实机 4K 帧 bench：YOLO **9/9 检出 event**，分数 0.73~0.98，能认「腐败交易」油画；
      · 旧「紫色壳 + 掩码模板」只认紫色面板 ⇒ 油画类 0 检出；
      · 「41 张 art 平图模板匹配」实机会误检角色头发且 5.6 秒 ⇒ 不作为实现保留。
    故：先 YOLO；YOLO 没给 event 时才走旧的紫色壳路径（保留它是因为它有离线用例覆盖）。
    """
    # ★ 2026-12-02（作者裁定 C·A）：**界面域闸门**。
    #   `divergent.onnx` 是在**局内画面**上训练的；暂停面板/主页/结算等不属于训练域
    #   （实测：暂停面板的角色大图被 model 判 event 0.812）。
    #   `kind` 由调用方传它**已经算好的**界面类型 ⇒ 零额外开销，不在这里再做 OCR。
    if kind is not None and kind != "in_run":
        return []

    try:
        from sr_od.app.div_uni.m7a_port import event_yolo as _ey

        _yolo = _ey.event_boxes(bgr)
        if _yolo:
            # YOLO 的框已在原图坐标，且模型自带 NMS ⇒ 直接做颜色校验后返回
            try:
                _h, _w = bgr.shape[:2]
                _keep = []
                for _b in _yolo:
                    _x1, _y1 = int(_b[0][0]), int(_b[0][1])
                    _x2, _y2 = int(_b[1][0]), int(_b[1][1])
                    _crop = bgr[max(0, _y1):_y2, max(0, _x1):_x2]
                    if _crop.size == 0:
                        continue
                    _ok, _smean, _cf = verify_event_crop(_crop)
                    if _ok:
                        _keep.append(_b)
                    else:
                        print("  [EV-YOLO] 颜色校验不过 S=%.1f CF=%.1f ⇒ 丢弃" % (_smean, _cf), flush=True)
                if _keep:
                    return _keep
            except Exception:                        # noqa: BLE001
                return _yolo
    except Exception as _e:                          # noqa: BLE001
        print(f"  [EV-YOLO] 未启用（{type(_e).__name__}）⇒ 退回紫色壳模板", flush=True)

    boxes: list[tuple] = []
    for b in shell_boxes(bgr):
        score = confirm_by_shell_template(bgr, b)
        if score >= min_shell_score:
            boxes.append(b)
    if not boxes:                                  # 外壳一个都没过 ⇒ 兜底
        boxes = direct_template_boxes(bgr)
    out: list[tuple] = []
    for b in boxes + direct_template_boxes(bgr):
        if not any(_iou(b, c) > 0.7 for c in out):
            out.append(b)

    # ★ 2026-11-30（作者裁定 A）：出口统一做**颜色/饱和度校验**。
    #   灰度模板只负责"找候选"；"是不是事件"由 verify_event_crop 决定。
    #   实测：灯泡/文字这类灰度物体 S≈35，事件 S≈107+ ⇒ 在这里被挡掉。
    try:
        _h, _w = bgr.shape[:2]
        _k = _frame_scale(_w)
        _keep: list[tuple] = []
        for _b in out:
            _x1, _y1 = int(_b[0][0] * _k), int(_b[0][1] * _k)
            _x2, _y2 = int(_b[1][0] * _k), int(_b[1][1] * _k)
            _crop = bgr[max(0, _y1):_y2, max(0, _x1):_x2]
            if _crop.size == 0:
                continue
            _ok, _smean, _cf = verify_event_crop(_crop)
            if _ok:
                _keep.append(_b)
            else:
                print("  [EV] 剔除不可信候选 S=%.1f CF=%.1f" % (_smean, _cf), flush=True)
        return _keep
    except Exception:                                  # noqa: BLE001
        return out



def _oblique_template_boxes(bgr, min_score: float = 0.55, max_hits: int = 2) -> list[tuple]:
    """**斜视角兜底**：把模板横向压扁几档再匹配（斜看平面矩形 ≈ 一边被压扁）。

    作者 2026-11-30 提示「可能是从斜方向看画框，导致识别不出来」后实测：
      常规档 0 命中，压扁 fx=0.7 + 缩放 0.6 ⇒ 0.611 分，框准确。
    只在 `direct_template_boxes` 全灭时调用，避免每条帧都多花时间。
    """
    import cv2

    if bgr is None:
        return []
    paths = template_paths()
    if not paths:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    H, W = gray.shape[:2]
    q = 4
    small = cv2.resize(gray, (W // q, H // q), interpolation=cv2.INTER_AREA)
    cand = []
    for p in paths:
        tg = _load(p, cv2.IMREAD_GRAYSCALE)
        if tg is None:
            continue
        for fx in OBLIQUE_SQUASH:
            t_sq = cv2.resize(tg, (max(24, int(tg.shape[1] * fx)), tg.shape[0]),
                              interpolation=cv2.INTER_AREA)
            for sc in OBLIQUE_SCALES:
                w, h = int(t_sq.shape[1] * sc / q), int(t_sq.shape[0] * sc / q)
                if w < 24 or h < 24 or w >= small.shape[1] or h >= small.shape[0]:
                    continue
                tt = cv2.resize(t_sq, (w, h), interpolation=cv2.INTER_AREA)
                res = cv2.matchTemplate(small, tt, cv2.TM_CCOEFF_NORMED)
                _mn, mx, _ml, loc = cv2.minMaxLoc(res)
                cand.append((float(mx), fx, sc, loc, t_sq))
    cand.sort(key=lambda t: -t[0])
    hits, used = [], []
    for score0, fx, sc, loc, t_sq in cand:
        if len(hits) >= max_hits:
            break
        cx, cy = loc[0] * q, loc[1] * q
        if any(abs(cx - ux) < 120 and abs(cy - uy) < 120 for ux, uy in used):
            continue
        pad = max(80, int(t_sq.shape[1] * sc * 0.30))
        x0, y0 = max(0, cx - pad), max(0, cy - pad)
        x1 = min(W, cx + int(t_sq.shape[1] * sc) + pad)
        y1 = min(H, cy + int(t_sq.shape[0] * sc) + pad)
        roi = gray[y0:y1, x0:x1]
        best = (0.0, None)
        for k in (-0.05, 0.0, 0.05):
            sc2 = sc + k
            if sc2 <= 0.1:
                continue
            w, h = int(t_sq.shape[1] * sc2), int(t_sq.shape[0] * sc2)
            if w < 40 or h < 40 or w >= roi.shape[1] or h >= roi.shape[0]:
                continue
            tt = cv2.resize(t_sq, (w, h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(roi, tt, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc2 = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), (x0 + loc2[0], y0 + loc2[1], w, h))
        if best[1] is None or best[0] < min_score:
            continue
        x, y, w, h = best[1]
        used.append((cx, cy))
        k = _frame_scale(W)
        hits.append(((x / k, y / k), ((x + w) / k, (y + h) / k)))
        try:
            print("斜视角兜底命中：fx=%.2f scale=%.2f 分%.3f", fx, sc, best[0])
        except Exception:                    # noqa: BLE001
            pass
    return hits


def _iou(a, b) -> float:
    ax1, ay1 = a[0]
    ax2, ay2 = a[1]
    bx1, by1 = b[0]
    bx2, by2 = b[1]
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = ix * iy
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0

# ============================================================================
# 真身校验（作者 2026-11-30 裁定 A：灰度匹配负责找候选，本函数负责验真身）
# ----------------------------------------------------------------------------
# 实测依据（离线，242 正样本 / 2 负样本）：
#   · 事件裁剪 S 均值 min=40.6 中位=60.4；负样本（灯泡 UI / 文字）max=39.8
#   · 实机真实事件框 S=107~178；灯泡 34.6
#   · 紫占比**不可用**：事件里 0.00~0.54 都有
# ============================================================================
EV_S_MIN = 40.0          #: 饱和度均值下限
EV_CF_MIN = 18.0         #: 色彩丰富度（Hasler）下限，弱约束


def _crop_feats(crop) -> tuple[float, float]:
    """裁剪块的 (S 均值, 色彩丰富度)。"""
    small = cv2.resize(crop, (96, 128))
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    s_mean = float(hsv[..., 1].mean())
    b, g, r = (small[..., 0].astype("float32"), small[..., 1].astype("float32"),
               small[..., 2].astype("float32"))
    rg = r - g
    yb = 0.5 * (r + g) - b
    cf = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2)
               + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    return s_mean, cf


def verify_event_crop(crop) -> tuple[bool, float, float]:
    """这块裁剪像不像事件画框：返回 (是否通过, S 均值, 色彩丰富度)。

    灰度模板会丢掉颜色 ⇒ 灰色 UI 图标也能骗到 0.62 的相关性；
    事件画框饱和度远高于 UI 图标，这一步专门挡这类假阳性。
    """
    if crop is None or crop.size == 0 or crop.shape[0] < 32 or crop.shape[1] < 24:
        return False, 0.0, 0.0
    s_mean, cf = _crop_feats(crop)
    return (s_mean >= EV_S_MIN and cf >= EV_CF_MIN), s_mean, cf

