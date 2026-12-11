# -*- coding: utf-8 -*-
"""现场实测转向增益（**唯一实现**，A7 从旧路径搬来）。

由来说明见 `runner._rotate_feature_to_center` 的注释；本模块只负责
「发一个已知位移 → 量目标移动了多少像素 → 算出 counts/px 增益」。

⚠ 符号约定：本函数**只返回幅度**（≥0）；方向由调用方（`CameraGain.counts_for_px`）
  的符号公式决定 —— 旧路径 2026-11-09 的教训就是"方向和幅度混在一起算"。
"""
from __future__ import annotations

import time

#: 探测用的鼠标位移（旧路径实测值 500；太小会被噪声淹没，太大可能把目标切出画面）
PROBE_COUNT = 500

#: 位移下限：低于这个值认为增益不可信（旧路径同值 0.05）
GAIN_MIN_ABS = 0.05


def probe_gain(getter, move_rel, probe_count: int = PROBE_COUNT,
               settle: float = 0.32) -> float | None:
    """实测增益。

    Args:
        getter: 无参函数 → 目标框中心 x（float）或 None。
        move_rel: 接受一个 count 的函数（发一次鼠标相对位移）。
        probe_count: 探测位移大小。
        settle: 发完之后等多久再测（旧路径 0.32s）。

    Returns:
        |Δpx / count|（counts/px 的倒数关系由调用方换算），拿不到返回 None。
    """
    x1 = getter()
    if x1 is None:
        return None
    move_rel(probe_count)
    time.sleep(settle)
    x2 = getter()
    if x2 is None:
        return None
    g = abs((float(x2) - float(x1)) / float(probe_count))
    if g < GAIN_MIN_ABS:
        return None
    return g
