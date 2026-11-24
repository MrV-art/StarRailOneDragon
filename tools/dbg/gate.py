"""CaptureGate —— 全仓**唯一**允许调用 ``controller.get_screenshot()`` 的入口。

为什么必须收敛到一处
--------------------
2026-11-24 23:0x 实测（重要教训）：我加了个"每 2 秒录一帧"的后台线程，
它与自动化主循环**并发**调用 ``controller.get_screenshot()``，结果 YOLO 检测
当场失效 —— 同一帧离线回放能检出真门（``((667,196),(831,410))``），实时却全部
``None``，害我以为"4K 下模板失效"，白走半天。

所以这里做三件事：
1. **串行化**：所有截图都在同一把锁里做，任何线程都安全；
2. **短缓存**：``min_interval`` 秒内的重复请求直接复用上一帧（识别与录制都要帧时，
   不会把控制器打爆，也不会互相抢状态）；
3. **广播**：订阅者在**锁外**被回调（拿到与返回值同一帧），录制方不会拖慢识别。

与 compat 的衔接（不需要改 compat）
----------------------------------
``one_dragon_bridge.make_frame_provider(controller)`` 只用到 ``controller.get_screenshot()``，
所以把 gate 当成伪控制器喂进去即可::

    gate = CaptureGate(ctl)
    Screenshot.set_frame_provider(make_frame_provider(gate))

``tools/dbg/__init__.py::attach()`` 已经封装好这段。
"""

from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional, Tuple

import numpy as np


class CaptureGate:
    """线程安全的单点截图器。"""

    def __init__(self, controller, min_interval: float = 0.0):
        """
        :param controller: 任何有 ``get_screenshot() -> np.ndarray | None`` 的对象
        :param min_interval: 缓存窗口（秒）。0 表示每次都真抓。
        """
        self._ctl = controller
        self._min = max(0.0, float(min_interval))
        self._lock = threading.RLock()
        self._frame: Optional[np.ndarray] = None
        self._ts = 0.0
        self._subs: List[Callable[[np.ndarray, float], None]] = []
        self.stats = {"grabs": 0, "cached": 0, "errors": 0, "callbacks": 0}

    # -- compat 契约 ---------------------------------------------------
    def get_screenshot(self) -> Optional[np.ndarray]:
        """与 ``controller.get_screenshot()`` 同签名（compat 直接把它当控制器用）。"""
        return self.grab()

    # -- 主入口 ---------------------------------------------------------
    def grab(self) -> Optional[np.ndarray]:
        """取一帧（线程安全）。失败时返回上一帧（可能为 None），绝不抛异常。"""
        subs: Tuple[Callable[[np.ndarray, float], None], ...] = ()
        frame = None
        ts = 0.0
        with self._lock:
            now = time.monotonic()
            if self._frame is not None and self._min > 0 and (now - self._ts) < self._min:
                self.stats["cached"] += 1
                return self._frame
            try:
                f = self._ctl.get_screenshot()
            except Exception:                        # noqa: BLE001
                self.stats["errors"] += 1
                return self._frame
            if f is None or not isinstance(f, np.ndarray):
                self.stats["errors"] += 1
                return self._frame
            self._frame = f
            self._ts = time.monotonic()
            self.stats["grabs"] += 1
            frame, ts = f, self._ts
            subs = tuple(self._subs)
        # 回调在锁外：录制方慢也不会阻塞识别
        for cb in subs:
            try:
                cb(frame, ts)
            except Exception:                        # noqa: BLE001
                pass
            else:
                with self._lock:
                    self.stats["callbacks"] += 1
        return frame

    # -- 订阅 -----------------------------------------------------------
    def subscribe(self, cb: Callable[[np.ndarray, float], None]) -> Callable[[], None]:
        """订阅每一帧（在抓帧线程里被调用，务必快进快出）。返回取消订阅函数。"""
        with self._lock:
            self._subs.append(cb)

        def _unsub() -> None:
            with self._lock:
                if cb in self._subs:
                    self._subs.remove(cb)

        return _unsub

    @property
    def latest(self) -> Optional[np.ndarray]:
        """最近一帧（不触发抓帧）。"""
        with self._lock:
            return self._frame

    @property
    def latest_ts(self) -> float:
        with self._lock:
            return self._ts

    def summary(self) -> dict:
        with self._lock:
            return dict(self.stats)
