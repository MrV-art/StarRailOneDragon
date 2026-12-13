# -*- coding: utf-8 -*-
"""战斗右上角开关状态识别（**只读，不点按钮**）。

作者 2026-12-12 的规则：
    · 自动战斗/倍速 **默认记住开关状态** ⇒ 新开一场战斗不用设置；
    · 但**主线剧情战斗**会强制「手动 + 一倍速」，打完不恢复 ⇒ 之后就会变成
      「白色且可调节（关闭）」状态，需要我们点开；
    · 判据：**黄色（开）或 被划掉/不可调节（游戏强制）都算正常**，
      只有「白色且可调节」才是要处理的。

本模块当前只实现**「黄色=开」的确认**（作者裁决 A）：
    · 能确认"黄" ⇒ 放心走；
    · 确认不了 ⇒ 返回 "unknown"，**绝不盲点按钮**（右上角旁边就是敌方名牌，点错代价高）。
    · 「白色可调」与「划掉不可调」需要真机样本才能区分，等采样后补（见 docs/状态素材索引.md）。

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


def auto_battle_state(frame=None) -> tuple[str, float]:
    """自动战斗按钮状态：``("on", 分数)`` / ``("unknown", 分数)``。

    只认「金黄开启态」。返回 unknown 时**调用方不许点按钮**（等样本补齐）。
    """
    if frame is None:
        from sr_od.app.div_uni.m7a_compat import auto

        frame = auto.screenshot()
    tpl = _load("auto_on", AUTO_ON_TEMPLATE)
    sc = _roi_score(frame, BATTLE_BTN_ROIS["auto"], tpl)
    if sc < 0:
        return "unknown", sc
    return ("on" if sc >= TOGGLE_ON_MIN else "unknown"), sc


def speed_state(frame=None) -> tuple[str, float]:
    """二倍速按钮状态。**暂无「开启态」模板**（素材缺口），恒为 unknown。"""
    return "unknown", -1.0


def describe(frame=None) -> str:
    """一行日志用：``自动战斗=on(1.00) 二倍速=unknown 暂停=—``。"""
    a, asc = auto_battle_state(frame)
    s, ssc = speed_state(frame)
    return f"自动战斗={a}({asc:.2f}) 二倍速={s}" + (f"({ssc:.2f})" if ssc >= 0 else "")
