# -*- coding: utf-8 -*-
"""进入差分宇宙的导航流程（我们自己实现，替代 M7A 的 screens.json 状态机）。

为什么需要它
------------
移植过来的 ``DivergentUniverse`` 在 ``start_war()`` 里要求「已处在差分宇宙
模式选择界面」；M7A 用它的 BFS 状态机从任意界面点过去，我们没有搬那套。
所以这里用**我们熟悉的、够用的**最小步骤把界面推到模式选择：

    主世界/任意界面 → 打开指南 → 差分宇宙 → 「开始游戏」→（有「继续进度」就点）

每一步都用 OCR 找文本再点击，并且**点完立即验证**（``screen.current_screen()``）；
任一步失败就返回 False，由调用方决定重试还是放弃 —— 绝不静默继续。

⚠️ 实机联调提示
--------------
OCR 文本与按钮位置在不同分辨率/语言下可能有差异。本文件里的文本常量集中在
``TEXTS`` 一处；如果实机发现某步点不中，先看 ``log`` 里是哪一步，再改常量。
（我们旧脚本 ``div_uni_auto.py`` 里的 ``enter_via_guide`` 是同一套思路，可对照。）
"""

from __future__ import annotations

import time
from typing import Optional

from sr_od.app.div_uni.m7a_compat import auto, log, screen

#: 界面上的关键文本（OCR 匹配用）
TEXTS = {
    "guide": ("指南", "星际和平指南"),          # 主界面右下角/菜单里的「指南」
    "divergent": ("差分宇宙",),                # 指南里的差分宇宙入口
    "start": ("开始游戏",),                    # 差分宇宙主界面的「开始游戏」
    "continue": ("继续进度",),                 # 有存档时的「继续进度」
    "mode_select": ("模式选择",),              # 模式选择页标题
    # 模式选择页的两张卡（子页）。移植代码会用 change_to("..._normal"/"..._cycle") 请求切换。
    "mode_normal": ("常规演算",),
    "mode_cycle": ("周期演算",),
    "confirm": ("确定", "确认"),
}

#: 子页名 → 需要点的文本
MODE_TEXT = {
    "divergent_mode_select_normal": "mode_normal",
    "divergent_mode_select_cycle": "mode_cycle",
}


def _click_text(candidates: tuple[str, ...],
                timeout: float = 8.0,
                interval: float = 1.0,
                threshold: float = 0.85) -> bool:
    """OCR 找到任一候选文本并点击。返回是否点中。"""
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        for text in candidates:
            box = auto.find_element(text, "ocr", threshold)
            if box:
                (x1, y1), (x2, y2) = box
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                log.info("点击「%s」@(%d,%d)", text, cx, cy)
                if auto._input is not None and hasattr(auto._input, "click_standard"):
                    auto._input.click_standard(cx, cy)      # 走桥接层：标准坐标 → 真实坐标
                else:
                    auto.click_element_with_pos((cx, cy))
                return True
        time.sleep(interval)
    log.warning("在 %.0fs 内没找到文本 %s", timeout, candidates)
    return False


def _back_to_world(timeout: float = 20.0) -> bool:
    """尽量回到主世界（连续 ESC，直到不再处于差分宇宙相关界面）。"""
    for i in range(6):
        cur = screen.current_screen()
        if cur in ("main", "unknown"):
            return True
        log.info("当前 %s，按 ESC 回退（第 %d 次）", cur, i + 1)
        auto.press_key("esc")
        time.sleep(1.2)
    return screen.current_screen() in ("main", "unknown")


def navigate_to_mode_select(timeout: float = 180.0) -> bool:
    """把界面导航到「差分宇宙 - 模式选择」。

    返回 True 表示 ``screen.current_screen()`` 已确认在模式选择（或其子页）。
    """
    started = time.monotonic()

    def left() -> float:
        return max(0.0, timeout - (time.monotonic() - started))

    cur = screen.current_screen()
    log.info("入口流程开始，当前界面：%s", cur)

    # 已经在模式选择（或子页）→ 什么都不用做
    if cur in ("divergent_mode_select", "divergent_mode_select_normal", "divergent_mode_select_cycle"):
        log.info("已在模式选择界面，跳过导航")
        return True

    # 局内：先用 ESC 退到大厅/主世界，再走正常入口
    if cur == "divergent_in_run":
        log.info("当前在局内，先退回到大厅/主世界")
        _back_to_world()

    # ① 指南
    if not _click_text(TEXTS["guide"], timeout=min(10.0, left())):
        log.warning("没找到「指南」入口")
        return False
    time.sleep(1.0)

    # ② 差分宇宙
    if not _click_text(TEXTS["divergent"], timeout=min(10.0, left())):
        log.warning("指南里没找到「差分宇宙」")
        return False

    # ③ 开始游戏 / 继续进度（有存档时优先继续）
    got_start = _click_text(TEXTS["start"], timeout=min(12.0, left()))
    if not got_start:
        if not _click_text(TEXTS["continue"], timeout=min(8.0, left())):
            log.warning("既没找到「开始游戏」也没找到「继续进度」")
            return False

    # ④ 验证
    ok = screen.wait_for_screen_change("divergent_mode_select", timeout=min(30.0, left()))
    if ok:
        log.info("已进入模式选择界面")
    else:
        log.warning("导航结束但界面仍未确认（当前 %s）", screen.current_screen())
    return ok


def navigate_to_mode_select_mode(mode: str, timeout: float = 60.0) -> bool:
    """导航到模式选择的**子页**（常规/周期）。

    移植代码里 ``choose_level()`` 之前会 ``change_to("divergent_mode_select_cycle")``
    或 ``..._normal``，那一步就是靠这里点对应的卡片完成的。
    """
    target = "divergent_mode_select_%s" % mode
    if screen.current_screen() == target:
        return True
    if not navigate_to_mode_select(timeout=timeout):
        return False

    key = MODE_TEXT.get(target)
    if key is None:
        return screen.wait_for_screen_change(target, timeout=10)

    if not _click_text(TEXTS[key], timeout=min(12.0, timeout)):
        log.warning("模式选择页没找到「%s」", TEXTS[key][0])
        return False
    ok = screen.wait_for_screen_change(target, timeout=min(20.0, timeout))
    if ok:
        log.info("已切到 %s", target)
    else:
        log.warning("切换 %s 后界面未确认（当前 %s）", target, screen.current_screen())
    return ok


def install_entry_hook(enable: bool = True) -> None:
    """把本模块注册给 ``screen.change_to``，让移植代码能请求导航。

    :param enable: False 表示注销（收尾时调用，避免钩子污染其它流程）
    """

    if not enable:
        screen.set_entry_hook(None)
        log.info("入口钩子已注销")
        return

    def _hook(target: str) -> bool:
        if target in MODE_TEXT:
            mode = "cycle" if target.endswith("cycle") else "normal"
            return navigate_to_mode_select_mode(mode)
        if target.startswith("divergent_mode_select"):
            return navigate_to_mode_select()
        log.warning("入口钩子不支持目标界面：%s", target)
        return False

    screen.set_entry_hook(_hook)
    log.info("入口钩子已注册（支持 divergent_mode_select / _normal / _cycle）")
