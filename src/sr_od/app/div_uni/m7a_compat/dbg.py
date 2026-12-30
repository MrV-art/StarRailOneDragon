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
    # ★ 2026-11-30（作者要求）：决策同步刷到屏幕 HUD + 状态 JSON（/divuni/status 页面）
    try:
        from sr_od.app.div_uni.m7a_port import hud as _hud

        _act = str(fields.get("phase") or fields.get("result") or fields.get("why") or "")
        _det = ", ".join(f"{k}={v}" for k, v in list(fields.items())[:4])
        _state_s = str(gate or "")
        _hud.set(state=_state_s, action=_act, detail=_det)
        _ctx = "  ".join(f"{k}={v}" for k, v in _CONTEXT.items())
        _det2 = (_det + "  " + _ctx).strip() if _ctx else _det
        _HEARTBEAT.update(state=_state_s, action=_act, detail=_det2,
                          last_ts=time.time())
        _write_status_json(_state_s, _act, _det2)
        start_heartbeat()        # 第一次决策就把心跳开起来（幂等）
    except Exception:                    # noqa: BLE001
        pass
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
    try:
        # ★ 2026-12-31（作者：统一日志）：决策也写进 .log/div_uni.log（原来只在 hud/status json）
        from sr_od.app.div_uni.m7a_compat import log as _m7a_log
        import json as _json

        _m7a_log.info("决策[%s] %s", gate, _json.dumps(payload, ensure_ascii=False, default=str))
    except Exception:                    # noqa: BLE001
        pass


def _round_if_float(x):
    return round(x, 2) if isinstance(x, float) else x


def snapshot(reason: str, **data) -> None:
    """事故快照：让录制方把"最近 N 帧 + 之后几帧"落盘（滚动帧环）。"""
    event("snapshot", reason=reason, **data)


def stats() -> dict:
    """统计（供 selftest/诊断）：事件数与会话时长。"""
    return {"events": _COUNT, "elapsed": round(elapsed(), 3), "attached": _SINK is not None}

def receipt(observe, action, verify, result, **extra) -> None:
    """记录一次**闭环回执**：「这一轮看到了什么、做了什么、怎么验的、结论是什么」。

    ★ 2026-11-28 17:4x（按 skill `closed-loop-workflow` 的 ⑦ 项补）：
      decision 记的是"某个判据选了什么"，但复盘时更需要"**这一轮**的完整闭环"：
      观测值 → 动作 → 验证信号 → 命名终态。有了它，出问题能直接定位"哪一轮、哪一步、验没验"。

    字段约定：
      observe : 观测到的关键值（阶段行 / 界面类型 / 门框宽 / 位移等），dict
      action  : 做了什么（"press_f" / "walk 0.45s" / "click 继续进度"），str
      verify  : 用什么信号验证、验到了什么，dict
      result  : **命名终态**之一（success/clean_noop/blocked/exhausted/stagnated/error）
    """
    def _norm(v, depth: int = 0):
        """递归规整：元组→列表、浮点→2 位、长字符串→截断、嵌套 dict 也处理。

        ★ 2026-11-28 17:5x：第一版只规整了 extra，带 300 字符的 observe 直接写爆回执。
        """
        if depth > 4:
            return "…"
        if isinstance(v, dict):
            return {str(k): _norm(x, depth + 1) for k, x in list(v.items())[:24]}
        if isinstance(v, (list, tuple)):
            return [_norm(x, depth + 1) for x in list(v)[:24]]
        if isinstance(v, float):
            return _round_if_float(v)
        if isinstance(v, str) and len(v) > 120:
            return v[:120]
        return v

    payload = {k: _norm(v) for k, v in extra.items()}
    event("receipt", observe=_norm(observe), action=_norm(action),
          verify=_norm(verify), result=_norm(result), **payload)
    try:
        from sr_od.app.div_uni.m7a_compat import log as _m7a_log
        import json as _json

        _m7a_log.info("回执 %s", _json.dumps(
            {"observe": observe, "action": action, "verify": verify, "result": result,
             **payload}, ensure_ascii=False, default=str))
    except Exception:                    # noqa: BLE001
        pass

# ---------------------------------------------------------------- 状态页数据文件
#: DSH 插件 `dsh-divuni-status` 读它来渲染 /divuni/status（手机远程可看，与游戏画面零交集）
_STATUS_FILE = r"D:\_GAME_miHoYo_StarRail_OneDragon\debug\divuni_status.json"
_STATUS_HISTORY: list = []
#: 状态卡三要素：当前状态 / 识别到什么 / 下一步做什么
_VIEW: dict = {"kind": "", "seen": "", "next": ""}


#: 运行上下文（状态页展示用）：由 runner 每轮更新，decide 时一并写进状态文件
_CONTEXT: dict = {}


def set_view(kind: str | None = None, seen: str | None = None,
             next_action: str | None = None) -> None:
    """更新"状态卡"三要素（作者 2026-11-30 要求）：

      kind        —— 当前**状态机**状态（in_run / pause / du_confirm …）
      seen        —— **识别到了什么**（阶段、标题牌数、事件候选数、F 提示…）
      next_action —— **下一步要做什么**（"点确认" / "FINE 居中" …）

    与 `decide()` 并行：decide 记"做了什么决策"，这里记"现在看懂了什么、接下来做什么"。
    """
    if kind is not None:
        _VIEW["kind"] = str(kind)
    if seen is not None:
        _VIEW["seen"] = str(seen)
    if next_action is not None:
        _VIEW["next"] = str(next_action)


def set_context(**kw) -> None:
    """更新运行上下文（阶段、标题牌数、候选数…），下一次 decide 就会带上。"""
    for k, v in kw.items():
        if v is not None:
            _CONTEXT[k] = v


def get_context() -> dict:
    return dict(_CONTEXT)


def _write_status_json(state: str, action: str, detail: str) -> None:
    """把当前状态写进 JSON（供 /divuni/status 页面）。异常一律吞掉，绝不影响主流程。"""
    import json
    import time as _time

    _STATUS_HISTORY.append({"t": _time.strftime("%H:%M:%S"), "text": f"{state} · {action}"})
    del _STATUS_HISTORY[:-12]
    try:
        with open(_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump({"ts": int(_time.time()), "state": state, "action": action,
                       "detail": detail, "kind": _VIEW.get("kind", ""),
                       "seen": _VIEW.get("seen", ""), "next": _VIEW.get("next", ""),
                       "history": list(_STATUS_HISTORY)}, f,
                      ensure_ascii=False)
    except Exception:                        # noqa: BLE001
        pass

# ---------------------------------------------------------------------------
# 心跳：只要**进程活着**就刷新状态文件的 ts
# ---------------------------------------------------------------------------
# 作者 2026-11-30：「状态卡没更新」 —— 原来只在 decide() 时写文件，
# 而入口链（OneDragon 的 entry 流程）长时间不调用我们的 decide ⇒ 卡片一直显示旧数据。
# 现在起一个后台线程，每 1.5 秒把"最后一次状态"重写一遍（ts = now），
# 脚本一挂掉 ts 就不再更新 ⇒ 卡片自动变红提示"脚本没在跑"。
_HEARTBEAT = {"on": False, "state": "start", "action": "", "detail": "",
              "last_ts": 0.0}
#: 超过这么多秒没有新决策 ⇒ 状态卡显示 idle（避免一直挂着旧状态）
_IDLE_AFTER = 10.0


def start_heartbeat(interval: float = 1.5) -> None:
    if _HEARTBEAT["on"]:
        return
    _HEARTBEAT["on"] = True
    import threading
    import time as _beat_t

    def _beat():
        # ★ 2026-11-30：原来这里用 `_time.sleep`，而 `_time` 只在别的函数里局部导入
        #   ⇒ 第一轮就 NameError，线程静默死掉，状态卡永远不刷新（作者当场发现）。
        while _HEARTBEAT["on"]:
            try:
                # ★ 2026-11-30：超过 _IDLE_AFTER 秒没有新决策 ⇒ 明确写 idle，
                #   避免卡片一直显示上一次的旧状态（作者看到「为什么这里还是旧的」就是这个）
                _last = float(_HEARTBEAT.get("last_ts") or 0.0)
                if _last and _HEARTBEAT.get("state") != "idle" and (time.time() - _last) > _IDLE_AFTER:
                    _HEARTBEAT.update(state="idle", action="脚本未在跑",
                                      detail="超过 %.0f 秒没有新决策" % _IDLE_AFTER)
                _write_status_json(_HEARTBEAT["state"], _HEARTBEAT["action"],
                                   _HEARTBEAT["detail"])
            except Exception:                # noqa: BLE001
                pass
            _beat_t.sleep(interval)

    threading.Thread(target=_beat, name="divuni-status-heartbeat", daemon=True).start()


def stop_heartbeat() -> None:
    _HEARTBEAT["on"] = False
