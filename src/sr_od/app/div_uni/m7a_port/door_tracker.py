# -*- coding: utf-8 -*-
"""门位置跟踪器（带**控制输入**的 α-β 滤波）—— 处理"门被角色挡住"。

作者 2026-11-29 的关键观察：
    「角色本来就在中心，被角色挡住了，说明确实到中心了」
    —— 所以"贴到门前时检测不到门"不是失败信号，而是**已居中**的强证据。

前人成熟做法（这里用第 ① 个，最简单且可解释）：
    ① **α-β 滤波 / 卡尔曼滤波**（控制输入已知的预测-校正）—— 本文件实现
    ② OpenCV CSRT/KCF 相关滤波跟踪器：检测到就 init，之后短时遮挡仍能跟踪
    ③ 纯开环推算（只用我们自己发的转向量积分）—— 精度差，作为兜底

状态模型（一维，门中心在屏幕上的 x）：
    x: 门中心 x（px）
    v: 方向增益（px / 单位 dx_ratio）—— 因为"我们转了 dx"能被精确预测
预测：x_pred = x - v * dx_ratio      （向右转 dx>0 ⇒ 门在屏幕上左移）
校正：err = z - x_pred; x = x_pred + α·err; v = v + β·err/dx

α=0.65、β=0.25 是常见起步值（α-β 滤波经验区间 0.3~0.8 / 0.1~0.4）。
"""

from __future__ import annotations


class DoorTracker:
    """门中心的一维 α-β 跟踪器（带已知控制输入）。"""

    def __init__(self, v0: float = 3460.0, alpha: float = 0.65, beta: float = 0.25,
                 center_px: float = 960.0):
        self.x: float | None = None
        self.v: float = v0            # px per unit dx_ratio（实测 ≈3460）
        self.alpha = alpha
        self.beta = beta
        self.center = center_px
        self.misses = 0               # 连续丢失次数
        self.last_dx = 0.0

    # ---- 预测/校正 ----
    def predict(self, dx_ratio: float) -> float:
        if self.x is None:
            return self.center
        self.x = self.x - self.v * dx_ratio
        self.last_dx = dx_ratio
        return self.x

    def update(self, center_px: float, dx_ratio: float) -> float:
        """用实测门中心校正。"""
        if self.x is None:
            self.x = center_px
            self.misses = 0
            return self.x
        pred = self.x
        err = center_px - pred
        self.x = pred + self.alpha * err
        if abs(dx_ratio) > 1e-4:
            self.v = self.v + self.beta * (err / dx_ratio)
            self.v = max(500.0, min(12000.0, self.v))   # 限幅，防发散
        self.misses = 0
        return self.x

    def miss(self) -> float:
        """检测不到门时调用：只靠预测推进，返回当前估计。"""
        self.misses += 1
        return self.x if self.x is not None else self.center

    # ---- 判据 ----
    def error(self) -> float:
        return (self.x if self.x is not None else self.center) - self.center

    def likely_centered(self, tol_px: float, miss_factor: float = 1.5) -> bool:
        """丢失时判断"是否其实已居中"（= 被角色挡住）。

        条件：已经有估计 且 连续丢失 ≥1 次 且 |误差| ≤ tol*miss_factor
        """
        if self.x is None or self.misses < 1:
            return False
        return abs(self.error()) <= tol_px * miss_factor
