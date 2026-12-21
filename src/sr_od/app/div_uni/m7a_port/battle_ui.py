# -*- coding: utf-8 -*-
"""战斗右上角开关状态识别（**只读，不点按钮**）。

作者 2026-12-12 的规则：
    · 自动战斗/倍速 **默认记住开关状态** ⇒ 新开一场战斗不用设置；
    · 但**主线剧情战斗**会强制「手动 + 一倍速」，打完不恢复 ⇒ 之后就会变成
      「白色且可调节（关闭）」状态，需要我们点开；
    · 判据：**黄色（开）或 被划掉/不可调节（游戏强制）都算正常**，
      只有「白色且可调节」才是要处理的。

2026-12-20 起**两种开关都实现**（作者给了「二倍速+自动都关」的实机素材，并要求判据跨背景通用）：
    · `auto_battle_state` → on（金黄 + 金星标）/ off（灰白、无星）/ unknown；
    · `speed_state` → on（亮白 + 金星标）/ off（灰白、无斜杠）/ slashed（灰 + 斜杠 = 不可调）/ unknown；
    · 判据 = 金星标（`STAR_ROIS`）+ 字形墨水高通二值 IoU（`GLYPH_ROIS` + `assets/.../battle_ui/*_ink.png`）
      + 字形存在闸门；旧 `auto_on.png`（带背景）只作兜底。
    · 认不出 ⇒ "unknown"，**绝不盲点按钮**（右上角旁边就是敌方名牌，点错代价高）。

为什么不用「金色像素占比」：实测非战斗帧（金黄落叶背景）占比高达 0.70，
而战斗帧里自动战斗图标占比才 0.085 ⇒ 颜色占比不可用。改用**图标模板匹配**：

| 帧 | 模板分 |
|---|---|
| 战斗帧（自动战斗=金黄） | **1.000** |
| 非战斗帧（金黄背景） | 0.053 |
| 选祝福页 | 0.186 |
| 暂停面板 | 0.101 |

⇒ 阈值 0.75 有极大安全余量。
"""
from __future__ import annotations

import os

#: 三个按钮的归一化 ROI（x, y, w, h）——实测金色图标中心 (0.921, 0.062)
BATTLE_BTN_ROIS = {
    "speed": (0.830, 0.000, 0.070, 0.120),   # 二倍速（在自动战斗左边）
    "auto": (0.885, 0.000, 0.075, 0.120),    # 自动战斗
    "pause": (0.945, 0.000, 0.055, 0.120),   # 暂停（无开关态）
}

#: 「自动战斗已开启（金黄）图标」模板
_TPL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..",
                        "assets", "m7a", "images", "battle_ui")
AUTO_ON_TEMPLATE = os.path.normpath(os.path.join(_TPL_DIR, "auto_on.png"))

#: 模板分阈值（正样本 1.000 / 负样本 ≤0.19）
TOGGLE_ON_MIN = 0.75

_cache: dict = {}


def _load(name: str, path: str):
    if name in _cache:
        return _cache[name]
    import cv2

    tpl = cv2.imread(path) if os.path.isfile(path) else None
    _cache[name] = tpl
    return tpl


def _roi_score(frame, roi, tpl) -> float:
    """在 ROI 内做模板匹配，返回最高分（-1 表示 ROI 太小/无模板）。"""
    import cv2
    import numpy as np

    if tpl is None or frame is None:
        return -1.0
    # ★★ 2026-12-13：模板是 **1920 尺度**裁的，而生产帧是 **4K** —— 不归一化直接匹配，
    #   分数会被尺度差拉低（实测 4K 帧上只有 0.3x）。统一缩到 1920 再匹配。
    if frame.shape[1] > 2200:
        import cv2 as _cv2

        frame = _cv2.resize(frame, (1920, 1080), interpolation=_cv2.INTER_AREA)
    h_img, w_img = frame.shape[:2]
    x, y, w, h = roi
    sub = frame[int(y * h_img):int((y + h) * h_img), int(x * w_img):int((x + w) * w_img)]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return -1.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return float(np.nanmax(res))


#: ★ 2026-12-20（作者：「右上角的二倍速和自动都关掉了，可以截图取素材了。注意不同战斗场景的
#:   背景不一样，所以这次取的素材要想办法通用」）——
#:   旧 `auto_on.png` 是**带背景的裁片**：13 张真·金黄 on 的战斗帧里只有 5 张 ≥0.75，另 8 张
#:   0.52~0.73 判 unknown（背景蓝/绿/粉/暗一变就掉分）。所以新判据尽量**与背景无关**：
#:     ① 「开启星标」：图标正下方一颗金色四角星（只有 on 有）→ 数金色像素；
#:     ② 「字形墨水」：`gray - 高斯模糊(σ25)` 高通后二值化（背景被减掉）→ 与字形模板 IoU。
#:   实测（tests/test_battle_ui_states.py）：星标 on 11~28（auto）/ 12~18（speed），off 与非战斗中 0；
#:   字形 IoU：off 0.99~1.00、斜杠 0.80~0.89、on 0.59~0.84、非战斗 ≤0.34。
STAR_ROIS = {
    "speed": (0.858333, 0.055556, 0.015104, 0.008333),   # x, y, w, h（1920 归一化）
    "auto": (0.910417, 0.055556, 0.014583, 0.008333),
}
GLYPH_ROIS = {
    "speed": (0.852083, 0.027778, 0.028125, 0.027778),
    "auto": (0.905208, 0.030556, 0.023958, 0.024074),
}
STAR_MIN_PX = 6        # 实测 on 最低 11（auto）/ 12（speed）；off / 非战斗 0
# ★ 2026-12-20 作者新背景（雪地/亮灰）：**IoU 在亮背景上会掉**（白色光晕把笔画加粗：off 0.99→0.79~0.83、
#   auto 0.99→0.64~0.81）；改用**高通墨水强度 vs 二值字形的归一化相关 NCC**（对笔画粗细/背景亮度不敏感）：
#   新背景 auto off 0.83~0.92、speed off 0.92（与暗背景 0.92 一样）；on 0.73~0.89；非战斗 ≤0.50。
ICON_MIN_NCC = 0.60    # 字形「在」闸门（真图标 ≥0.68；非战斗 ≤0.50；金黄落叶 0.03）
SHAPE_MIN_NCC = 0.80   # off 字形 off 0.83~0.92；on 帧 0.76~0.89；未知/非战斗 ≤0.42
SLASH_MIN_NCC = 0.80   # 斜杠 0.90（4K）/ 0.8457（1920 的 battle_ult fixture）；on 0.71~0.72；off 0.74~0.75


def _std_frame(frame):
    """统一到 1920 尺度（ROI/模板都是 1920 标定；4K 帧先缩小）。"""
    import cv2

    if frame is not None and frame.shape[1] > 2200:
        frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)
    return frame


def _crop_norm(frame, roi):
    h_img, w_img = frame.shape[:2]
    x, y, w, h = roi
    return frame[int(y * h_img):int((y + h) * h_img), int(x * w_img):int((x + w) * w_img)]


def _gold_px(sub) -> int:
    """金色像素数（HSV：H 12~40、S≥70、V≥130）。"""
    import cv2

    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    m = ((hsv[:, :, 0] >= 12) & (hsv[:, :, 0] <= 40)
         & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 130))
    return int(m.sum())


def _ink_float(sub):
    """字形墨水**强度**（float32，0~255）：高通 = 灰度 − 高斯模糊(σ25) 的正部（背景被减掉 ⇒ 与场景无关）。

    为什么不二值化后 IoU：亮背景（雪地）上图标有白色光晕，笔画被加粗 ⇒ IoU 从 0.99 掉到 0.64~0.83；
    强度图 + NCC 不看"多粗"，只看"形状对不对"。
    """
    import cv2
    import numpy as np

    g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    bg = cv2.GaussianBlur(g, (0, 0), 25)
    return np.clip(g.astype(np.float32) - bg.astype(np.float32), 0.0, None)


def _ink_template(name: str):
    import cv2

    p = os.path.join(_TPL_DIR, name)
    if not os.path.isfile(p):
        return None
    img = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
    return None if img is None else (img > 127).astype("uint8")


def _shape_ncc(ink, tpl) -> float:
    """高通墨水强度图 vs 二值字形模板的**归一化相关**（TM_CCOEFF_NORMED，对笔画粗细/背景亮度不敏感）。"""
    import cv2

    if tpl is None or ink is None or ink.shape != tpl.shape:
        return 0.0
    r = cv2.matchTemplate(ink.astype("float32"), tpl.astype("float32"), cv2.TM_CCOEFF_NORMED)
    return float(r.max())



def _default_frame():
    """默认取帧 = 与其它 m7a_port 模块同一入口 `runner._frame_grab()`（P1 快照）。
    ★ 2026-12-21：原来写 `auto.screenshot()` —— `auto.screenshot` 是 PIL Image 属性、不可调用
    ⇒ 默认参数路径一直抛 TypeError 被吞（`_log_battle_toggles` 从未打出过一行）→ 空帧 → 判 unknown、不点。"
    """
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R

        return _R._frame_grab()
    except Exception:                                  # noqa: BLE001
        return None


def auto_battle_state(frame=None) -> tuple[str, float]:
    """自动战斗按钮状态：``on``（金星标 / 金黄模板）/ ``off``（灰白字形、无星）/ ``unknown``。

    只读；``unknown`` 时调用方不许点按钮。
    """
    if frame is None:
        frame = _default_frame()
    f = _std_frame(frame)
    if f is None:
        return "unknown", -1.0
    star = _gold_px(_crop_norm(f, STAR_ROIS["auto"]))
    ink = _ink_float(_crop_norm(f, GLYPH_ROIS["auto"]))
    n_off = _shape_ncc(ink, _ink_template("auto_off_ink.png"))
    gate = max(n_off, _shape_ncc(ink, _ink_template("auto_on_ink.png")))
    if gate >= ICON_MIN_NCC and star >= STAR_MIN_PX:
        return "on", min(1.0, star / 20.0)
    tpl = _load("auto_on", AUTO_ON_TEMPLATE)
    sc = _roi_score(f, BATTLE_BTN_ROIS["auto"], tpl)     # 旧模板（带背景）保留作兜底
    if sc >= TOGGLE_ON_MIN:
        return "on", sc
    if n_off >= SHAPE_MIN_NCC:
        return "off", n_off
    return "unknown", max(sc, gate)


def speed_state(frame=None) -> tuple[str, float]:
    """二倍速按钮状态：``on``（亮白+金星标）/ ``off``（灰白、无斜杠）/ ``slashed``（灰+斜杠=不可调）/ ``unknown``。"""
    if frame is None:
        frame = _default_frame()
    f = _std_frame(frame)
    if f is None:
        return "unknown", -1.0
    star = _gold_px(_crop_norm(f, STAR_ROIS["speed"]))
    ink = _ink_float(_crop_norm(f, GLYPH_ROIS["speed"]))
    n_off = _shape_ncc(ink, _ink_template("speed_off_ink.png"))
    n_sl = _shape_ncc(ink, _ink_template("speed_slash_ink.png"))
    gate = max(n_off, n_sl, _shape_ncc(ink, _ink_template("speed_on_ink.png")))
    if gate >= ICON_MIN_NCC and star >= STAR_MIN_PX:
        return "on", min(1.0, star / 20.0)
    if n_sl >= SLASH_MIN_NCC and n_sl > n_off:
        return "slashed", n_sl
    if n_off >= SHAPE_MIN_NCC:
        return "off", n_off
    return "unknown", max(n_off, n_sl)


def describe(frame=None) -> str:
    """一行日志用：``自动战斗=on(1.00) 二倍速=unknown 暂停=—``。"""
    a, asc = auto_battle_state(frame)
    s, ssc = speed_state(frame)
    return f"自动战斗={a}({asc:.2f}) 二倍速={s}" + (f"({ssc:.2f})" if ssc >= 0 else "")
