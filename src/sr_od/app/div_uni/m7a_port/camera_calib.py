# -*- coding: utf-8 -*-
"""转视角**在线标定**（自适应比例校准）—— 作者 2026-11-29 方案 P2。

为什么必须标定
--------------
视角转动只吃"原始鼠标增量"，而每台机器的 **DPI / 系统鼠标加速 / 游戏内灵敏度 /
分辨率** 都会改变"1 个 count 转多少度"。网上方案（火山引擎那篇、BetterGI 的
``MoveMouseBy(diff * dpi)``、绝区零一条龙的"自适应比例校准"）都指向同一个做法：
**不要预先推算，直接在线测**：

    发一个已知 count c  ⇒  实测特征在屏幕上移动了 dpx
    ⇒ gain = c / dpx   （counts 每像素）
    下次要移动 D 像素，就发 gain * D 个 count；再测再修（EMA）。

这样非线性（死区/加速）不需要建模，闭环自己吸收。本类只做"样本 → 增益估计"，
控制环在 ``runner._turn_to_door``。

鲁棒性
------
* 样本按方向分别记（右转/左转可能有轻微不对称）；
* 只用 |dpx| 在 ``min_px..max_px`` 的样本（太小是噪声，太大是特征已出画面）；
* 用**中位数**而不是均值（避免偶发误检把增益带飞）；
* 增益变化剧烈时逐步逼近（EMA），并限幅。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

#: 默认增益（还没标定过时的起点）。实测 r7x：转 0.313（≈3600 counts）后门移动约 840px
#: ⇒ 约 4.3 counts/px 起步，留一点余量取 5.0。
DEFAULT_COUNTS_PER_PX = 5.0

MIN_SAMPLE_PX = 25.0        # 小于这个位移噪声太大
MAX_SAMPLE_PX = 1200.0      # 大于这个特征可能被切出画面
EMA_ALPHA = 0.35
GAIN_MIN = 0.25
GAIN_MAX = 40.0


class CameraGain:
    """counts ↔ 像素 的自适应增益（按方向分开）。"""

    def __init__(self, store: Path | None = None, gain: float = DEFAULT_COUNTS_PER_PX):
        self.store = store
        self.gain = {1: gain, -1: gain}       # 1=向右转(dx>0)，-1=向左
        self.samples = {1: [], -1: []}
        self.updated_at = 0.0
        if store is not None:
            self.load()

    # ---- 持久化 ----
    def load(self) -> None:
        try:
            if self.store and self.store.is_file():
                data = json.loads(self.store.read_text(encoding="utf-8"))
                for k in ("1", "-1"):
                    v = float(data.get("gain", {}).get(k, DEFAULT_COUNTS_PER_PX))
                    self.gain[int(k)] = max(GAIN_MIN, min(GAIN_MAX, v))
                self.updated_at = float(data.get("updated_at", 0.0))
        except Exception:                    # noqa: BLE001 - 标定文件坏了就用默认值
            pass

    def save(self) -> None:
        if self.store is None:
            return
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            self.store.write_text(json.dumps({
                "gain": {str(k): round(v, 4) for k, v in self.gain.items()},
                "updated_at": self.updated_at or time.time(),
                "note": "counts per pixel（发 count 让特征移动 1px 所需的量）",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:                    # noqa: BLE001
            pass

    # ---- 标定 ----
    def record(self, count: float, dpx: float) -> bool:
        """记录一次样本：发了 ``count`` 个计数，特征移动 ``dpx`` 像素。"""
        if count == 0 or dpx == 0:
            return False
        sign = 1 if count > 0 else -1
        mag = abs(float(dpx))
        if not (MIN_SAMPLE_PX <= mag <= MAX_SAMPLE_PX):
            return False
        sample = abs(float(count)) / mag
        if not (GAIN_MIN <= sample <= GAIN_MAX):
            return False
        bucket = self.samples[sign]
        first = not bucket
        bucket.append(sample)
        del bucket[:-9]                      # 只保留最近 9 个
        bucket.sort()
        med = bucket[len(bucket) // 2]
        if first:                            # 首个样本直接采用（避免从 5.0 慢慢爬）
            self.gain[sign] = med
        else:
            self.gain[sign] = (1 - EMA_ALPHA) * self.gain[sign] + EMA_ALPHA * med
        self.gain[sign] = max(GAIN_MIN, min(GAIN_MAX, self.gain[sign]))
        self.updated_at = time.time()
        self.save()
        return True

    def counts_for_px(self, dpx: float) -> int:
        """把"想让特征移动多少像素"换算成要发的 count。

        ⚠ 符号：实测 count=+60 ⇒ 特征向左移 72px（特征位移与 count **反号**），
        所以像素方向 +dpx 对应的是 **负** count 那一侧的增益。
        第一版直接按 dpx 的符号取增益 ⇒ 拿到没标定过的那一侧（5.0），
        会让实际转角放大 6 倍，必须按 count 的符号取。
        """
        if dpx == 0:
            return 0
        count_sign = -1 if dpx > 0 else 1      # 特征向右 ⇒ 发负 count
        return int(round(count_sign * abs(dpx) * self.gain[count_sign]))

    # ---- 诊断 ----
    def describe(self) -> str:
        return (f"gain: 右={self.gain[1]:.2f} counts/px, 左={self.gain[-1]:.2f} counts/px"
                f"（样本 右{len(self.samples[1])}/左{len(self.samples[-1])}）")
