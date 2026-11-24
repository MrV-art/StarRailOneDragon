"""旁路调试事件总线（M0）。

设计原则：**未挂载时必须是 no-op**，挂载后也只旁路记录、不改任何判据与流程。
这样自动化代码里到处都是 ``event(...)`` 也不会带来风险（2026-11-24 的教训：
调试设施一旦会改行为，就没法区分"流程错了"还是"调试设施错了"）。

用法::

    from sr_od.app.div_uni.m7a_compat.dbg import event, snapshot

    event("state", name="battle_stage", why="阶段行=战斗")
    event("action", key="f", phase="press", why="F 提示稳定(3/3)")
    snapshot("门框消失但 F 未出现")

挂载方（``tools/dbg/__init__.py::attach``）通过 ``set_sink()`` 接管：
sink 收到 ``(kind: str, data: dict)``，自己决定是否落盘。
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

_LOCK = threading.Lock()
_SINK: Optional[Callable[[str, dict], None]] = None
_START = time.monotonic()
_COUNT = 0


def set_sink(sink: Optional[Callable[[str, dict], None]]) -> None:
    """挂载/卸载事件接收器（传 None 表示卸载，回到 no-op）。"""
    global _SINK
    with _LOCK:
        _SINK = sink


def enabled() -> bool:
    """当前是否有接收器（用于避免无谓的字符串拼装）。"""
    return _SINK is not None


def elapsed() -> float:
    """会话相对时间（秒）。"""
    return time.monotonic() - _START


def event(kind: str, **data) -> None:
    """记录一个事件；没挂载就什么都不做（并且不抛异常）。"""
    global _COUNT
    sink = _SINK
    if sink is None:
        return
    payload = dict(data)
    payload.setdefault("rel", round(elapsed(), 3))
    try:
        sink(kind, payload)
    except Exception:                      # noqa: BLE001 - 调试设施绝不能让主流程挂
        pass
    else:
        with _LOCK:
            _COUNT += 1


def snapshot(reason: str, **data) -> None:
    """事故快照：让录制方把"最近 N 帧 + 之后几帧"落盘（滚动帧环）。"""
    event("snapshot", reason=reason, **data)


def stats() -> dict:
    """统计（供 selftest/诊断）：事件数与会话时长。"""
    return {"events": _COUNT, "elapsed": round(elapsed(), 3), "attached": _SINK is not None}
