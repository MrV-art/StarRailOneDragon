# -*- coding: utf-8 -*-
"""界面状态机的最小替身 —— 只做「**验证**我在哪个界面」，不做「**导航**」。

为什么和 M7A 的做法不一样
--------------------------
M7A 有一套 ``assets/config/screens.json`` 驱动的 BFS 状态机（``screen.change_to``）：
从任意界面按最短路点若干下到目标界面。移植它需要连带搬 488 行 + 一张图，
而且它假设的入口（主世界→菜单→应用）与我们工程的 app 框架不一样。

所以我们只保留它**被用到的能力**：

* ``wait_for_screen_change(name)`` —— 轮询验证（纯只读，安全）
* ``change_to(name)`` —— **已经在该界面就直接通过**；不在则交给注册的
  **入口钩子**（``set_entry_hook``）去做真正的导航；都没有就明确抛错，
  绝不静默假装成功（M7A 在识别失败时也是抛异常，原因相同：猜错比停下更贵）。

我们自己负责导航的入口在 ``m7a_port/entry.py``。
"""

from __future__ import annotations

import re
import time
from typing import Callable, Optional

from . import log
from .automation import auto

# ---------------------------------------------------------------------------
# 界面 → 模板（资源名走 paths.resolve_asset，即 assets/m7a/ 下）
# ---------------------------------------------------------------------------
SCREEN_TEMPLATES: dict[str, list[str]] = {
    "divergent_main": [
        "./assets/images/screen/universe/divergent_main.png",
    ],
    "divergent_mode_select": [
        "./assets/images/screen/universe/divergent_mode_select.png",
    ],
    "divergent_mode_select_normal": [
        "./assets/images/screen/universe/mode_select_normal.png",
    ],
    "divergent_mode_select_cycle": [
        "./assets/images/screen/universe/mode_select_cycle.png",
        "./assets/images/screen/universe/mode_select_cycle2.png",
    ],
    "main": [
        "./assets/images/screen/main.png",
    ],
}

#: 「局内」的判据：左上角阶段图标（与 M7A 的 ``check_stage`` 用的是同一个模板）
IN_RUN_TEMPLATE = "./assets/images/screen/divergent_universe/stage.png"
#: 阶段图标所在区域（比例裁剪，左上角）
IN_RUN_CROP = (33 / 1920, 52 / 1080, 68 / 1920, 60 / 1080)   # (x, y, 宽, 高)，与 M7A check_stage 一致

#: 局内阶段行区域（左上角「（1/13）第一位面-战斗」）
# ★ 2026-12-10 实测：y 只到 5.5% 时阶段行**被横切**（文字只露上半截）⇒ OCR 只读到残片；
#   放宽到 0~9%、x 0~40%（条带 768x97），take_screenshot 路径实测能读全。
IN_RUN_LINE_CROP = (0.0, 0.0, 0.40, 0.090)
#: 阶段行特征：括号进度 1/13 或「位面」二字。
#: ★ 2026-11-23 00:29 实机：**不能**用「左上角有「差分宇宙」四个字」当兜底 ——
#:   周期演算详情页左上角同样写着「差分宇宙」，会把大厅误判成局内，
#:   于是 ensure_ready 直接跳过入口、loop 在那个页面空转（看起来像卡住）。
_IN_RUN_LINE_RE = re.compile(r"[(（]\s*\d+\s*/\s*\d+\s*[)）]|位面")

#: 局内**覆盖层**的标题（选面具/选方程/选祝福…）：这些界面没有阶段行，
#: 但标题区会写面板名。与 M7A ``check_title()`` 认得的那批保持一致。
IN_RUN_TITLES = ("欢愉假面", "选择方程", "选择祝福", "选择奇物", "丢弃奇物",
                 "奇物损毁", "愿力满盈", "选择下一站", "事件", "选择站点卡",
                 "存档管理", "混沌药箱", "人才管理阶段")
#: 标题区裁剪（M7A check_title 用的同一块）
TITLE_CROP = (96 / 1920, 63 / 1080, 142 / 1920, 34 / 1080)

#: 判断顺序：先具体后笼统（mode_select 的子页面必须先判，否则会被父页吞掉）
SCREEN_ORDER = [
    "divergent_mode_select_cycle",
    "divergent_mode_select_normal",
    "divergent_mode_select",
    "divergent_main",
    "main",
]

#: 认界面用的阈值。
#: ★ 2026-11-22 实机：M7A 的 ``divergent_main.png`` 对 4.7 版「乐园漫记」主界面
#:   实测只有 **0.872**，而画面有动画/光效，分数会抖动 ⇒ 0.85 会偶发漏判。
#:   降到 0.82，并配合下面的 OCR 兜底。
SCREEN_THRESHOLD = 0.82

#: 模板全都不中时的 OCR 兜底（慢约 0.5~1s，但能扛版本差异）
OCR_FALLBACK: dict[str, tuple[tuple[str, ...], tuple[float, float, float, float]]] = {
    "divergent_main": (("开始游戏", "乐园漫记"), (0.55, 0.60, 0.99, 0.99)),
    "divergent_mode_select": (("模式选择", "常规演算", "周期演算"), (0.10, 0.20, 0.95, 0.95)),
}

_forced_screen: Optional[str] = None
#: current_screen 缓存（秒）：单次判定要 6 个模板 + 最多 5 次 OCR 兜底，实测可达 9 秒；
#: 调用方常连续判多次 ⇒ 缓存 1.2 秒。
_CACHE: dict = {"screen": None, "ts": 0.0, "ttl": 1.2, "unknown_ttl": 3.0}
_entry_hook: Optional[Callable[[str], bool]] = None


# ---------------------------------------------------------------------------
# 钩子
# ---------------------------------------------------------------------------
def set_entry_hook(hook: Optional[Callable[[str], bool]]) -> None:
    """注册「导航到某界面」的实现（由 ``m7a_port/entry.py`` 提供）。传 None 清除。"""
    global _entry_hook
    _entry_hook = hook


def force_screen(name: Optional[str]) -> None:
    """强制认定当前界面（离线回放/测试用；生产别用）。"""
    global _forced_screen
    _forced_screen = name


# ---------------------------------------------------------------------------
# 判定
# ---------------------------------------------------------------------------
def is_in_run() -> bool:
    """是否已在差分宇宙**局内**。

    两级判据（★ 2026-11-22 实机补齐）：
      ① 左上角阶段图标（`stage.png`）—— 区域地图里才有；
      ② 左上角「差分宇宙」字样 —— 选面具/选站点这类**覆盖层没有阶段图标**，
         只有「差分宇宙 · 欢愉假面」这行标题（实测 OCR 稳定读出「差分宇宙」）。
    只判 ① 会把「选择一张面具」这种开局界面误判成"不在局内"，进而让入口流程
    一直等到超时（实机踩过）。
    """
    if auto.find_element(IN_RUN_TEMPLATE, "image", SCREEN_THRESHOLD, crop=IN_RUN_CROP) is not None:
        return True
    # 兜底：阶段行文字特征（选面具等覆盖层没有阶段图标，但有「（1/13）第一位面-…」）
    line = auto.get_single_line_text(crop=IN_RUN_LINE_CROP, max_retries=1) or ""
    if line and _IN_RUN_LINE_RE.search(line):
        return True
    # 覆盖层（选面具/选方程…）：看标题区
    title = auto.get_single_line_text(crop=TITLE_CROP, max_retries=1) or ""
    if title and any(t in title for t in IN_RUN_TITLES):
        return True
    # ★ 2026-12-14（要跑连续跑时实测）：上面三条都会漏「选择祝福 / 选择奖励」这种
    #   **全屏面板** —— 阶段图标与阶段行都被面板盖住，标题区也不是 IN_RUN_TITLES 里的词。
    #   此时 `current_screen()` 也返回 unknown ⇒ ensure_ready 以为"不在局内"⇒ 跑入口里瞎点。
    #   唯一实现是 `runner._screen_kind()` + `ui_flow.IN_AREA_STATES`（闸门 ㉕ 定案），
    #   这里只做**委托**，不另写判据。
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF

        if _UF.is_in_area_state(_R._screen_kind()):
            return True
    except Exception:                                    # noqa: BLE001
        pass
    return False


#: `_screen_kind()` 的「局内」状态（含覆盖层）→ `divergent_in_run`
#:   （与 ui_flow.IN_AREA_STATES / LEGACY_STATE_ALIAS 同源；`_screen_kind` 的名字更细）
_IN_RUN_KINDS = (
    "in_run", "choice_page", "mask", "station_select", "event_panel", "reward_popup",
    "event_story", "event_options",   # ★ 2026-12-31：事件页拆状态（作者 A）
    "talent_recruit",   # ★ 2026-12-31（作者）：人才管理阶段·招聘阶段
    "reward_panel", "enemy_info", "item_desc", "supply_popup", "settle_report",
    "adventure_exit", "pause",
)
#: 其余需要名字对照的状态（`_screen_kind()` → OneDragon 名）
_KIND_TO_SCREEN = {
    "du_home": "divergent_main",
    # ★ 2026-12-30（作者：已知界面补进状态机）：差分宇宙「周期演算/常规演算」详情页
    "du_detail": "divergent_detail",
    "main": "main",
    "world_entrance": "main",
}


def _mode_subpage() -> str:
    """模式选择页的子页名（normal / cycle）——**只认模板**（`MODE_TEXT` 依赖这两个名字）。

    不能从 `_screen_kind()` 拿：它只知道「模式选择」这一层（du_mode_select）。
    """
    for name in ("divergent_mode_select_cycle", "divergent_mode_select_normal"):
        for tpl in SCREEN_TEMPLATES.get(name, []):
            if auto.find_element(tpl, "image", SCREEN_THRESHOLD) is not None:
                return name
    return "divergent_mode_select"


def current_screen(refresh: bool = True) -> str:
    """返回当前界面名；判断不出返回 ``"unknown"``。

    ★ 2026-12-15（工程治理 G1，`docs/工程治理-屎山清理路线图.md`）：
      以前这里**自己**跑 6 个模板 + 5 次 OCR 兜底，和 `runner._screen_kind()` 是**两套**
      判定 ⇒ 同一个界面两边能给出不同答案（被顶下线弹窗：`_screen_kind='kicked'`，
      这里 `unknown` ⇒ 恢复链按 ESC 白走）。现在唯一判定是 `runner._screen_kind()`，
      这里只做「名字对照 + 缓存」；`_forced_screen`（测试注入）照旧优先。
    """
    if _forced_screen is not None:
        _CACHE["screen"] = _forced_screen
        _CACHE["ts"] = time.monotonic()
        return _forced_screen
    now = time.monotonic()
    if _CACHE["screen"] is not None:
        # 保留旧缓存语义：unknown 判得贵、缓存久一点；已知界面用短缓存。
        ttl = _CACHE["unknown_ttl"] if _CACHE["screen"] == "unknown" else _CACHE["ttl"]
        if (not refresh) and (now - _CACHE["ts"] < ttl):
            return _CACHE["screen"]
    name = "unknown"
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R

        kind = _R._screen_kind()
        if kind in _IN_RUN_KINDS:
            name = "divergent_in_run"
        elif kind == "du_mode_select":
            name = _mode_subpage()
        else:
            name = _KIND_TO_SCREEN.get(kind, "unknown")
    except Exception as exc:                          # noqa: BLE001
        log.debug("current_screen 委托 _screen_kind 失败：%s", exc)
    _CACHE["screen"] = name
    _CACHE["ts"] = time.monotonic()
    return name

def wait_for_screen_change(name: str, timeout: float = 60.0, interval: float = 0.5) -> bool:
    """轮询等待界面变成 ``name``。超时返回 False（不抛错，交给调用方决定）。

    注：M7A 的原实现超时后会走 ``log_and_raise``；这里保持"返回 False"，
    因为调用方 ``DivergentUniverse`` 自己会处理失败路径，抛错反而更难收拾。
    """
    if name == "divergent_main":
        # M7A 的语义：divergent_main 是「差分宇宙那一片」，只要已经在差分宇宙里就算过：
        # 主界面 / 模式选择（含子页）/ 局内 都接受。
        # 否则移植代码里 start() 的第一步会白等 60 秒（实机前预判）。
        accepted = ("divergent_main", "divergent_in_run",
                    "divergent_mode_select", "divergent_mode_select_normal",
                    "divergent_mode_select_cycle")
    else:
        accepted = (name,)
    deadline = time.monotonic() + max(0.0, timeout)
    last_log = 0.0
    while time.monotonic() < deadline:
        cur = current_screen()
        if cur in accepted:
            return True
        now = time.monotonic()
        if now - last_log > 3.0:
            log.debug("等待界面 %s（当前 %s）", name, cur)
            last_log = now
        time.sleep(interval)
    log.warning("等待界面 %s 超时 %.0fs（当前 %s）", name, timeout, current_screen())
    return False


def change_to(name: str, timeout: float = 30.0) -> bool:
    """确保处在 ``name`` 界面。

    * 已经在 → 直接 True（这是最常见的情况，因为导航由我们自己的入口完成）
    * 不在 → 调入口钩子导航，再验证
    * 没有钩子 → 抛 ``NotImplementedError``（明确失败，不假装成功）
    """
    cur = current_screen()
    if cur == name:
        return True

    if _entry_hook is None:
        raise NotImplementedError(
            "当前界面是 %r，需要导航到 %r，但没有注册入口钩子。"
            "请先用我们自己的流程进入差分宇宙（见 m7a_port/entry.py），"
            "或调用 screen.set_entry_hook(...) 注册导航实现。" % (cur, name)
        )

    log.info("界面 %s → %s：交给入口钩子导航", cur, name)
    if not _entry_hook(name):
        log.warning("入口钩子未能导航到 %s（当前 %s）", name, current_screen())
        return False
    return wait_for_screen_change(name, timeout=timeout)


def get_current_screen() -> str:
    """M7A 里几个地方用这个名字（等价于 current_screen）。"""
    return current_screen()
