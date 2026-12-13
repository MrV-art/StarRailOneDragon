# -*- coding: utf-8 -*-
"""影子模式：把「新路径的决策」跑一遍，但**一个输入都不发**。

用途（作者 2026-12-13 裁决 C1a）：
    旧主循环 `div_uni_auto.run()` 与新决策链 `runner._flow_step_once_raw()` 是两套实现。
    直接换过去风险高（C 组），所以先跑**影子对照**：每轮让新路径算一遍"它会做什么"，
    只记日志，用来证明两套决策是否等价。

难点（已扫过源码，2026-12-13）：
    输入不只有 runner 自己的 primitive，还有 **m7a_compat.auto 包装层**（runner 里
    `auto.press_key_down/up` 共 49 处、`auto.click_element_with_pos` 8 处、`mouse_click` 2 处）。
    只拦 runner 的 primitive ⇒ 影子会真的操作游戏 ✗。所以这里**两边都拦**：

    runner 侧：`_send_key_raw` / `_rel_move` / `_drag_rel` / `_send_click_norm` /
              `_sendinput_click` / `_left_click`
    auto 侧：  `press_key` / `press_key_down` / `press_key_up` /
              `click_element_with_pos` / `click_element` / `mouse_click` / `drag_mouse`

只读方法（screenshot / find_element / perform_ocr / …）**不动**，否则影子算不出决策。

用法：
    from sr_od.app.div_uni.m7a_port.shadow import shadow_input

    with shadow_input() as sh:
        conclusion = runner._flow_step_once_raw(dry=False)   # 内部输入全被吞掉
    print(sh.intents)      # 它本来会做什么（按键/点击序列）
"""
from __future__ import annotations

from contextlib import contextmanager

#: 被拦下的 runner 侧输入函数（模块级）
_RUNNER_FUNCS = (
    "_send_key_raw",
    "_rel_move",
    "_drag_rel",
    "_send_click_norm",
    "_sendinput_click",
    "_left_click",
    # ★ 2026-12-13：影子**不许写持久化状态** —— 否则假走的「无敌人」判定会污染
    #   `debug/runtime_state.json`，让后续真实运行跳过开怪（今天 13:18 已出现一次）。
    "_save_no_target_areas",
)

#: 被拦下的 auto 包装层方法（实例属性）
_AUTO_METHODS = (
    "press_key",
    "press_key_down",
    "press_key_up",
    "click_element_with_pos",
    "click_element",
    "mouse_click",
    "drag_mouse",
)

_active = False


def is_active() -> bool:
    """影子模式是否正在生效（输入函数据此变成 no-op）。"""
    return _active


class _Shadow:
    """记录"本来会发的输入"，供对照分析用。"""

    def __init__(self) -> None:
        self.intents: list[str] = []

    def record(self, what: str) -> None:
        self.intents.append(what)

    def clear(self) -> None:
        self.intents.clear()

    def summary(self) -> str:
        return f"{len(self.intents)} 次输入：" + "、".join(self.intents[:8]) + (
            " …" if len(self.intents) > 8 else "")


def _runner_module():
    """惰性导入 runner（避免循环导入）。"""
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _auto_singleton():
    from sr_od.app.div_uni.m7a_compat import auto

    return auto


@contextmanager
def shadow_input():
    """上下文内：所有输入变 no-op 并被记录；退出时**原样恢复**。"""
    global _active
    sh = _Shadow()
    runner = _runner_module()
    saved = {}

    def _make_noop(name: str):
        def _noop(*args, **kwargs):
            sh.record(f"{name}{args if args else ''}")
            return True     # 假装成功，让上游继续算决策

        _noop.__name__ = f"shadow_{name}"
        return _noop

    for fname in _RUNNER_FUNCS:
        if hasattr(runner, fname):
            saved[("runner", fname)] = getattr(runner, fname)
            setattr(runner, fname, _make_noop(fname))

    try:
        auto = _auto_singleton()
    except Exception:                    # noqa: BLE001 —— 没有包装层也能跑影子
        auto = None
    if auto is not None:
        for mname in _AUTO_METHODS:
            if hasattr(auto, mname):
                saved[("auto", mname)] = getattr(auto, mname)
                setattr(auto, mname, _make_noop("auto." + mname))

    _active = True
    try:
        yield sh
    finally:
        _active = False
        for (owner, name), fn in saved.items():
            if owner == "runner":
                setattr(runner, name, fn)
            elif auto is not None:
                setattr(auto, name, fn)
