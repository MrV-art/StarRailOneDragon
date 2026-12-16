# -*- coding: utf-8 -*-
"""差分宇宙 UI 徽标识别 —— 「未见图鉴」黄书圆标（2026-12-09 实机定案）。

含义（作者确认）
----------------
卡片（惊世奇迹 / 奇物 / 祝福…）右上角出现 **深色圆 + 黄色翻开的书** ⇒ 这张卡
**还没进过图鉴**；选中它即可开图鉴。

为什么用**圆形掩码**而不是方形模板
----------------------------------
卡片底色随类别变化：惊世奇迹是红橙渐变，奇物/祝福是蓝/紫…。方形模板会把底色一起
比进去 ⇒ 换个类别就失配（作者的担心，实测确有其事）。
圆形掩码只取圆内像素，**底色完全不参与计算**：把同一枚圆标贴到红橙/蓝/绿/紫/灰/白/黑
七种底色上，`TM_CCORR_NORMED + mask` 得分全部 **1.0000**。

实机标定（4K 3840x2160，2026-12-09 07:38「选择惊世奇迹」三选一）
----------------------------------------------------------------
* 左卡圆心 `(1264, 594)`、半径 36，有黄书；
* 中卡圆心 `(2241, 594)`，有黄书；
* 右卡同相对位置（≈`(3264, 594)`）只有暗菱形，**无**黄书。

模板资产（`assets/m7a/badge_book/`）
----------------------------------
    badge_disc_rgba.png   72x72 圆形色块（圆外 alpha=0）
    badge_disc_mask.png   同尺寸二值掩码（255=圆内）
    badge_glyph_bgr.png   只留黄书字形的色块
    badge_glyph_mask.png  黄书字形掩码（439 像素）

用法
----
    from sr_od.app.div_uni.m7a_port import badges
    hits = badges.find_badges()              # 全屏找，返回 [(cx, cy, score), ...]
    badges.has_badge_near(1264, 594)         # 某个卡片角落附近有没有
    badges.count_badges()                    # 「选择惊世奇迹」这屏应得 2（见上实机数据）
"""
from __future__ import annotations

import os
from functools import lru_cache

import cv2
import numpy as np

#: 模板目录（仓库相对；与 ui_icons 同风格）
_ASSET_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "assets", "m7a", "badge_book")
)

#: 圆形模板匹配阈值（实测真机 1.000 / 底色变化后仍 1.000，留余量）
DEFAULT_THRESHOLD = 0.95
#: 峰值抑制距离（像素）——两张卡相距 ~977px，取 60 足够
DEFAULT_NMS = 60


def _asset_path(name: str) -> str:
    """模板的真实路径。仓库内找不到时回退到 ``assets/m7a/badge_book`` 的相对定位。"""
    p = os.path.join(_ASSET_DIR, name)
    if os.path.isfile(p):
        return p
    # 兜底：从 src/sr_od/app/div_uni/m7a_port 往上找仓库根
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", "..", "..", "..", ".."))
    return os.path.join(root, "assets", "m7a", "badge_book", name)


@lru_cache(maxsize=1)
def load_templates() -> dict:
    """读入模板（RGB + mask）。返回 dict，缺文件时对应键为 None（调用方自行降级）。"""
    out: dict = {}
    disc_p = _asset_path("badge_disc_rgba.png")
    mask_p = _asset_path("badge_disc_mask.png")
    glyph_p = _asset_path("badge_glyph_bgr.png")
    gmask_p = _asset_path("badge_glyph_mask.png")

    disc = cv2.imread(disc_p, cv2.IMREAD_UNCHANGED)
    if disc is not None and disc.shape[2] == 4:
        out["disc_bgr"] = disc[:, :, :3].copy()
    else:
        out["disc_bgr"] = disc
    out["disc_mask"] = cv2.imread(mask_p, cv2.IMREAD_GRAYSCALE)
    out["glyph_bgr"] = cv2.imread(glyph_p)
    out["glyph_mask"] = cv2.imread(gmask_p, cv2.IMREAD_GRAYSCALE)

    # 掩码尺寸必须与模板一致，否则 matchTemplate 直接报错（SIGSEGV 风险），提前校验
    for k_tpl, k_mask in (("disc_bgr", "disc_mask"), ("glyph_bgr", "glyph_mask")):
        tpl, msk = out.get(k_tpl), out.get(k_mask)
        if tpl is not None and msk is not None and tpl.shape[:2] != msk.shape[:2]:
            raise ValueError(
                "模板与掩码尺寸不一致：%s %s vs %s %s" % (k_tpl, tpl.shape[:2], k_mask, msk.shape[:2])
            )
    return out


def report_templates() -> str:
    """自检用：列出模板是否就位（启动时打一行日志，避免"静默失效"）。"""
    t = load_templates()
    parts = []
    for k in ("disc_bgr", "disc_mask", "glyph_bgr", "glyph_mask"):
        v = t.get(k)
        parts.append("%s=%s" % (k, "缺失" if v is None else "%dx%d" % (v.shape[1], v.shape[0])))
    return "badge_book 模板：" + "，".join(parts) + "｜目录 " + _ASSET_DIR


def _grab() -> np.ndarray | None:
    """整屏 4K 截图（延迟导入 div_uni_auto，避免循环导入）。"""
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto

        return DU.screenshot()
    except Exception:  # noqa: BLE001
        return None


def _norm(x: np.ndarray) -> np.ndarray:
    return np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)


def find_badges(
    screen_bgr: np.ndarray | None = None,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    nms: int = DEFAULT_NMS,
    use_glyph: bool = False,
) -> list[tuple[int, int, float]]:
    """全屏找「未见图鉴」圆标，返回 ``[(圆心x, 圆心y, 得分), ...]``（按得分降序）。

    :param use_glyph: True 用黄书字形模板（更轻更抗缩放）；False 用圆形色块（更严）
    """
    tpls = load_templates()
    img = screen_bgr if screen_bgr is not None else _grab()
    if img is None:
        return []
    tpl = tpls["glyph_bgr" if use_glyph else "disc_bgr"]
    msk = tpls["glyph_mask" if use_glyph else "disc_mask"]
    if tpl is None or msk is None:
        return []
    if img.shape[0] < tpl.shape[0] or img.shape[1] < tpl.shape[1]:
        return []
    if img.ndim == 2:                       # 传灰度进来也能用（内部转 BGR）
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    res = _norm(cv2.matchTemplate(img, tpl, cv2.TM_CCORR_NORMED, mask=msk))
    h, w = tpl.shape[:2]
    hits: list[tuple[int, int, float]] = []
    work = res.copy()
    for _ in range(32):
        _min_v, max_v, _min_l, max_l = cv2.minMaxLoc(work)
        if max_v < threshold:
            break
        cx, cy = max_l[0] + w // 2, max_l[1] + h // 2
        hits.append((int(cx), int(cy), float(max_v)))
        cv2.circle(work, max_l, nms, 0.0, -1)   # 抑制邻域
    return hits


def glyph_score_at(cx: int, cy: int, screen_bgr: np.ndarray | None = None) -> float:
    """在给定圆心附近用**黄书字形**复核（第二判据，抗"别的圆形图标"）。"""
    tpls = load_templates()
    tpl, msk = tpls.get("glyph_bgr"), tpls.get("glyph_mask")
    img = screen_bgr if screen_bgr is not None else _grab()
    if tpl is None or msk is None or img is None:
        return 0.0
    h, w = tpl.shape[:2]
    x1, y1 = max(0, cx - w), max(0, cy - h)
    x2, y2 = min(img.shape[1], cx + w), min(img.shape[0], cy + h)
    roi = img[y1:y2, x1:x2]
    if roi.shape[0] < h or roi.shape[1] < w:
        return 0.0
    res = _norm(cv2.matchTemplate(roi, tpl, cv2.TM_CCORR_NORMED, mask=msk))
    return float(res.max())


def has_badge_near(
    cx: int,
    cy: int,
    screen_bgr: np.ndarray | None = None,
    *,
    radius: int = 45,
    threshold: float = DEFAULT_THRESHOLD,
) -> bool:
    """**某个卡片右上角附近**有没有黄书圆标。

    用于「三选一」场景：先按版式拿到每张卡的右上角坐标，再逐个问。
    """
    tpls = load_templates()
    tpl, msk = tpls.get("disc_bgr"), tpls.get("disc_mask")
    img = screen_bgr if screen_bgr is not None else _grab()
    if tpl is None or msk is None or img is None:
        return False
    x1, y1 = max(0, cx - radius), max(0, cy - radius)
    x2, y2 = min(img.shape[1], cx + radius), min(img.shape[0], cy + radius)
    roi = img[y1:y2, x1:x2]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return False
    res = _norm(cv2.matchTemplate(roi, tpl, cv2.TM_CCORR_NORMED, mask=msk))
    return float(res.max()) >= threshold


def count_badges(screen_bgr: np.ndarray | None = None, *, threshold: float = DEFAULT_THRESHOLD) -> int:
    """这屏上有几个「未见图鉴」标。

    ★ 2026-12-09 实机基准：「选择惊世奇迹」三选一 → **2**（左卡、中卡有，右卡没有）。
    """
    return len(find_badges(screen_bgr, threshold=threshold))
