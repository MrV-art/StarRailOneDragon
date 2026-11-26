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


def decide(gate: str, **fields) -> None:
    """记录一次**决策**：在哪个门（gate）上、依据什么、选了什么。

    ★ 2026-11-26 21:5x：复盘时最大的痛点是"日志只写结果、不写为什么"，
      要翻几十行才能猜出它为什么没按 F。``decide`` 把这些写成一条结构化事件：

          {"kind":"decision","data":{"gate":"press_f","label":"随意门","outcome":"panel"}}

      ``gate`` 是决策点名字（dispatch / find_door / door_candidate / approach_door /
      press_f / station_pick / event_page），其余字段是该决策的**证据**。
      字段会自动规整成 JSON 可序列化（元组→列表、浮点保留 2 位、长文本截断）。
      没挂载 sink 时是 no-op（与其他事件一致）。
    """
    payload = {}
    for k, v in fields.items():
        if isinstance(v, tuple):
            v = [(_round_if_float(x)) for x in v]
        elif isinstance(v, list):
            v = [(_round_if_float(x)) for x in v]
        elif isinstance(v, float):
            v = _round_if_float(v)
        elif isinstance(v, str) and len(v) > 60:
            v = v[:60]
        payload[k] = v
    # ★ 2026-11-26 22:0x：这里**不能**写成 ``event("decision", gate=gate, **payload)`` ——
    #   一旦 fields 里也有 gate（例如分类事件 ``_decide("gate", gate="event_page")``），
    #   Python 会报 duplicate keyword argument（运行期 TypeError，直接崩主循环）。
    #   统一做法：把决策名放进 payload，再整体展开；分类事件的细分字段用 ``which``。
    payload["gate"] = gate
    event("decision", **payload)


def _round_if_float(x):
    return round(x, 2) if isinstance(x, float) else x


def snapshot(reason: str, **data) -> None:
    """事故快照：让录制方把"最近 N 帧 + 之后几帧"落盘（滚动帧环）。"""
    event("snapshot", reason=reason, **data)


def stats() -> dict:
    """统计（供 selftest/诊断）：事件数与会话时长。"""
    return {"events": _COUNT, "elapsed": round(elapsed(), 3), "attached": _SINK is not None}
