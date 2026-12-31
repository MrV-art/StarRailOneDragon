# -*- coding: utf-8 -*-
"""差分宇宙「进场 / 退场」的表驱动状态机（2026-12-07 定案）。

设计来源：``docs/状态机.md`` §「3.4 进场/退场：表驱动」。

为什么改成表
------------
旧实现把每条边都写成一个分支（``enter_via_guide`` 里 if/elif + ``enter_divergent``
的 50 步循环），3.4 改版后新增/改名一个界面就要再写一段。这里把
**「当前状态 → 看到什么文字 → 做什么 → 去哪」** 放进两张数据表，
执行器（``run_table``）只有一份：

* 每一步只查**当前状态那一行** ⇒ N 个状态 = N 行，不是 N×M 组合；
* 新增界面 = 加一行数据，不改执行器；
* 三条兜底吸收所有意外：认不出（计数→具名失败）、认错（表自上而下，越具体越靠上）、
  动作无效（同状态重试，连续 3 次判失败）。

硬不变量（闸门会查）
--------------------
1. ESC 只出现在 ``in_run`` / ``world``（以及 ``lobby``）三行；
2. ``EXIT`` 表**不得**出现「结束并结算」，``STEPS`` 表**不得**出现「前往模拟宇宙」；
   选择页**不许用 ESC**（ESC 只会关掉弹窗，卡在白选，必须选卡+确认）
3. 点击一律走 ``entry.TEXTS`` 的文字精确匹配（白字形图标例外，已在行里登记兜底坐标）。

实测依据（2026-12-06 22:40–23:47 人工走通，截图在 ``debug_shots/divuni_guided/``）
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass

from sr_od.app.div_uni.m7a_compat import auto, log, screen
from sr_od.app.div_uni.m7a_port.ocr_text import normalize
from sr_od.app.div_uni.m7a_port import entry as E
from sr_od.app.div_uni.m7a_port import ui_icons as UI

#: 手机上「指南」入口所在菜单的关键文字（有 ≥2 个即认为在菜单）
MENU_KEYS = ("跃迁", "角色", "指南", "联机玩法", "导航")
#: 大世界特征（任一条命中即认为在主世界）
#: ★ 2026-12-07 实机：别放「黑塔」「空间站」—— 差分宇宙大厅有「黑塔的商店」，会被判成世界，
#:   于是「点前往参与 → 当成回世界 → ESC」来回弹（实测在 du_tab/世界 之间打了 5 个来回）。
WORLD_KEYS = ("收容舱段", "开拓之尾号", "雅利洛", "仙舟", "匹诺康尼")
#: 选择页（奇物/祝福/方程/惊世奇迹）的标题词 —— **唯一来源** ``choice.CHOICE_TITLES``，
#: 这里只做延迟取用，不复制一份（复制就是第二份实现）。
CHOICE_ROW_KEY = "愿力满盈"

#: 站点卡页的标题措辞（**唯一来源**，STEPS/EXIT 与 classify 都引用它）。
#: ★ 2026-12-13：旧路径 2026-11-08 踩过「这一屏标题是『选择站点卡』（少一个"一张"）」；
#:   4.1「乐园漫记」的**区域改造**页（指定1个区域附加随机信标/升级/删除）也是这个标题。
#:   作者裁决：「懒得分辨，识别右下角的这个确定点就行」⇒ 动作统一走 pick_station。
STATION_KEYS: tuple[str, ...] = ("选择一张站点卡", "选择站点卡", "站点卡")

#: ★ 2026-12-14（作者：加入状态机 + 可拓展）：**未支持区域 ⇒ 退出并结算** 的表。
#:   新增/取消一个区域只改这里（状态判据、动作都从它派生）。
#:   值 = 动作类型（只允许 "settle_exit"，见下方 _act 的实现）。
UNSUPPORTED_AREA_ACTIONS: dict[str, str] = {"冒险": "settle_exit"}

#: ★ 2026-12-15（作者）：**欢愉假面 · 选择一张面具**（开局/新一局开头的面具页）。
#:   必须判在 in_run 之前 —— 左上有「差分宇宙」标题，screen.is_in_run() 会先命中。
MASK_KEYS: tuple[str, ...] = ("欢愉假面", "选择一张面具")
#: 面具列表区（沿用 M7A 的 crop：x 396..568 / y 519..1004 @1920×1080 ⇒ 归一化）
#: ★ 2026-12-20：x 宽 0.090 → 0.174（到 0.38）。**选中态**面具名变成高亮宽条，OCR 框中心跑到
#:   x≈0.34（未选 0.251）——原框上界 0.296 把选中态名字裁掉 ⇒ 5/12 帧 `mask_candidates` 返回 []、
#:   生产走「兜底点中间」。证据 tests/data/sets/mask_name/（12 帧，见 debug/mask_scan.json）。
MASK_LIST_BOX = (0.206, 0.480, 0.174, 0.450)   # x, y, w, h（归一化）
#: 一个名字都读不到时的兜底点击位置（M7A `mask_positions[1]` 中心）
MASK_FALLBACK_XY = (0.2516, 0.6833)


def mask_candidates(rows) -> list:
    """从 OCR 行里挑面具列表候选：`[(name, rx, ry)]`（按 y 从上到下）。

    判据：文字**以「面具」结尾**且 len>2，落在 MASK_LIST_BOX 内（照 M7A 的 mask_crop）。
    """
    x1, y1, w, h = MASK_LIST_BOX
    out = []
    for (txt, rx, ry) in rows or []:
        t = (txt or '').strip()
        if len(t) <= 2 or not t.endswith('面具'):
            continue
        if not (x1 <= rx <= x1 + w and y1 <= ry <= y1 + h):
            continue
        out.append((t, rx, ry))
    out.sort(key=lambda r: r[2])
    return out

#: 灰度开关：0=只 BLOCKED 停手（现状） 1=只记日志「本应结算」 2=真去结算
SETTLE_ON_ADVENTURE = int(os.environ.get("SETTLE_ON_ADVENTURE", "1") or 1)     #: 选择页行在表里的判据锚点（左上角常有「愿力满盈」）


def choice_titles() -> tuple[str, ...]:
    """选择页标题词（延迟导入，避免模块加载就拉 cv2）。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    return tuple(CH.CHOICE_TITLES)


#: 差分宇宙大厅（主页）特征
#: ★ 2026-12-07 实测：手机菜单里也有「狸狸通信/展开」（差分宇宙入口卡）⇒ 不能拿它们判大厅，
#:   必须用大厅独有的按钮文字；否则手机菜单会被误判成 du_home（回归集 3 帧就是这么红的）。
LOBBY_KEYS = ("开始游戏", "拟合等级", "乐园漫记", "黑塔的商店", "概率艺术馆", "灵感回路")
#: 局内特征由 ``screen.is_in_run()`` 判，不靠文字（左上角阶段图标更稳）

#: 进场表：``(状态, 判据文字, 动作, 下一状态)``
#: 动作写法见 ``_act()``：``("esc",)`` / ``("text", "TEXTS键")`` /
#: ``("icon_text", 图标名, "TEXTS键")`` / ``("icon_xy", 图标名, (标准x, 标准y))``
def _in_run_line_like(texts) -> bool:
    """真·局内进度行：`(9/13)第二位面-首领` 这种形态才算（排除「位面饰品提取」）。"""
    import re

    pat = re.compile(r"[（(]?\d+\s*/\s*\d+[）)]?\s*第.{0,2}位面")
    for t in texts or ():
        if pat.search(str(t)):
            return True
    return False


STEPS: tuple[tuple[str, tuple[str, ...], tuple, str], ...] = (
    ("world",      WORLD_KEYS,                      ("esc",),                                "menu"),
    # ★ 2026-12-10：菜单里「指南」改成**文字优先**。字形模板在菜单里不可靠
    #   （菜单排版随活动变化；实测模板命中过上一行的「导航」，点空后形成 world↔menu 死循环）
    ("menu",       MENU_KEYS,                       ("text_then_icon", "guide", "guide"),      "guide"),
    ("guide",      ("星际和平指南",),                ("icon_xy", "planet_void", E.GUIDE_PLANET_STD), "fenxiang"),
    ("fenxiang",   ("旷宇纷争",),                    ("text", "divergent"),                   "du_tab"),
    ("du_tab",     ("前往模拟宇宙",),                 ("text", "participate"),                 "du_home"),
    ("du_home",    LOBBY_KEYS,                      ("text_any", "continue", "start"),       "in_run"),
)

#: 退场表：一条龙启动时先查这张（在局内也能先退出来做日常）
#: ★ 绝不允许「结束并结算」出现 —— 那会把整局结算掉（进度归零）。
EXIT: tuple[tuple[str, tuple[str, ...], tuple, str], ...] = (
    # 选择页 → 选一张卡并确认 → 回到区域（作者 2026-12-09 要求登记的路径）
    # ⚠️ 目标状态 in_run 目前是**假设**：作者指出「选择页回区域没那么简单」，
    #    正在用 tools/dbg/path_recorder.py 逐步录制真实路径；录完按实际改这一行。
    # ★ 2026-12-10：文档 du_mode_select / du_confirm 两行（此前漏实现）
    ("du_mode_select", ("模式选择",),                 ("text", "continue"),                    "du_confirm"),
    # ★ 2026-12-30（作者：已知界面补进状态机）：差分宇宙「周期演算 / 常规演算」详情页
    ("du_detail",  ("启动「差分宇宙」", "进入星阶模式"), ("text", "challenge"),                  "in_run"),
    # ★ 2026-12-31（作者）：人才管理阶段·招聘阶段
    ("talent_recruit", ("人才管理阶段", "招聘阶段"), ("pick_talent",),                     "in_run"),
    ("du_confirm",     ("确定继续进度",),              ("text", "confirm"),                     "in_run"),
    ("choice",     (CHOICE_ROW_KEY,),                ("pick_choice",),                        "station"),
    # ★ 2026-12-13（作者要求）：三种措辞都认 —— 旧路径 2026-11-08 就踩过
    #   「这一屏标题是『选择站点卡』（少一个"一张"）」⇒ 整段选卡被跳过、卡死。
    #   另有 4.1「乐园漫记」的**区域改造**页（指定1个区域附加信标/升级/删除）
    #   标题同样是「选择站点卡」⇒ 由 pick_station 动作里的"先点确定"兜掉，
    #   作者原话：「懒得分辨，识别右下角的这个确定点就行」。
    ("station",    STATION_KEYS,                     ("pick_station",),                       "popup_close"),
    # ★ 2026-12-14（作者：「那个面板也加入状态机呗」）：**「敌方信息」面板**（按 Z 弹出的敌人详情）。
    #   实测（tests/data/enemy_info_panel.png）：OCR 有「敌方信息 / 详情 / 技能 / 第1波」。
    #   面板开着会**遮住左上阶段行** ⇒ 旧逻辑把『阶段行读不到』当『进战成功』（假成功），
    #   于是怪没打、门没开、转圈找门死循环。现在是独立状态，动作=ESC 关掉。
    ("enemy_info",  ("敌方信息", "敌人信息"),          ("close_enemy_info",),                   "in_run"),
    # 升级提示是**可选**的：没出现时下一轮直接判成 in_run，不会卡住
    ("popup_close", ("点击空白处关闭",),              ("click_blank",),                        "in_run"),
    # ★ 2026-12-15（作者）：**欢愉假面 · 选择一张面具**（开局面具页）。
    #   M7A 的做法：读左侧列「…面具」名字 → 点第一个；读不到 → 点中间固定位置。
    ("mask",       MASK_KEYS,                        ("pick_mask",),                          "choice"),
    ("in_run",     ("位面",),                           ("pause_leave",),                        "world"),
    ("pause",      ("暂离",),                        ("text", "leave"),                       "world"),
    # ★ 2026-12-14（作者）：冒险等**未支持区域** ⇒ 退出并结算（表驱动，可拓展）。
    #   判据不是这里的关键词匹配，而是 runner 的四层闸；本行只提供「状态→动作→去向」。
    ("adventure_exit", ("冒险",),            ("settle_exit",),                         "world"),
    # ★ 2026-12-14（作者裁决 A）：13/13 打完后**进门即自动结算**（不需要暂停面板那套），
    #   本页正解是点「返回主界面」收尾；不点「结束并结算」（那一步早已由系统自动完成）。
    ("settle_report", ("分析报告",),                 ("text", "return_main"),                "world"),
    # ★ 2026-12-22（run52）：选择页「拥有祝福 / 拥有方程」详情浮层 ⇒ 点「收起」回选择页
    ("choice_detail", ("拥有祝福", "拥有方程"),      ("collapse_detail",),                   "choice"),
    ("du_tab",     ("前往参与",),                    ("esc",),                                "world"),
    ("du_home",    LOBBY_KEYS,                      ("esc",),                                "world"),
    ("fenxiang",   ("旷宇纷争",),                    ("esc",),                                "world"),
    ("guide",      ("星际和平指南",),                ("esc",),                                "world"),
    ("menu",       MENU_KEYS,                       ("esc",),                                "world"),
)

#: ★ 2026-12-13（作者裁决「甲」）：「在局内」到底指哪些界面。
#:   这 5 个界面**只可能在局内出现**，见到任一都算「在局内」。
#:   · in_run      —— 区域内自由走动（左上角有「位面」）
#:   · choice      —— 选卡/选祝福/选方程/选面具（局内才弹）
#:   · station     —— 选下一站（局内才弹）
#:   · popup_close —— 局内升级提示（点击空白处关闭）
#:   · pause       —— 暂停面板（副本里只有 暂离 / 结束并结算）
#:   ⚠ 不把 world/menu/guide/du_* 算进来 —— 那些是**局外**，清区域会造成
#:     2026-12-13 的『在大世界连按 ESC 找暂离』事故。
IN_AREA_STATES: tuple[str, ...] = ("in_run", "choice", "station", "popup_close", "pause", "talent_recruit")

#: 旧路径 `div_uni_auto.detect_state()` 的状态名 → ui_flow 状态名。
#:   ★ 两套状态机并存期的**唯一对照表**（㉕ 闸门校验旧路径只能用这张表判局内）。
#:   旧名 → 新名的依据是两者识别的是**同一个界面**（关键词同源）。
LEGACY_STATE_ALIAS: dict[str, str] = {
    "in_area": "in_run",
    "pause_panel": "pause",
    "pick_station": "station",
    "bless_choose": "choice",
    "pick_equation": "choice",
    "pick_miracle": "choice",
    "pick_mask": "choice",
    "pick_curio": "choice",
    "popup_blank": "popup_close",
    "phone_menu": "menu",
    "mode_select": "du_mode_select",
    "settle": "du_home",
    "event_dialog": "in_run",
    "roulette": "in_run",
    "device_curio": "in_run",
    "leave_confirm": "in_run",
    "misc_panel": "in_run",
    # ★ 2026-12-14（连续跑实测）：`runner._screen_kind()` 用的是**另一套名字**，
    #   这里补齐到局内状态，否则 `screen.is_in_run()` 在「选择祝福/选站点/奖励弹窗」
    #   这些全屏面板上一律 False ⇒ ensure_ready 以为不在局内 ⇒ 跑入口里瞎点。
    "choice_page": "choice",        # 选择祝福/方程/奇物
    "choice_detail": "choice",      # 选择页的「拥有祝福/方程」详情浮层（run52）
    "station_select": "station",    # 选择站点卡
    "reward_popup": "popup_close",  # 「获得物品」弹窗
    "supply_popup": "popup_close",
    "item_desc": "popup_close",     # 道具说明框（点 X 关）
    "event_panel": "in_run",        # 事件对话面板（旧名，拆状态前）
    "event_story": "in_run",        # ★ 2026-12-31：事件剧情文本页 → 局内
    "event_options": "in_run",      # ★ 2026-12-31：事件选项页 → 局内
    "enemy_info": "in_run",
}


def is_in_area_state(state: str | None) -> bool:
    """这个界面状态算不算「在局内」——**唯一判据**（旧新两套状态名都认）。

    作者 2026-12-13：是否在局内**只由状态机回答**；动作函数不许自己判界面。
    旧名先经 ``LEGACY_STATE_ALIAS`` 归一，再查 ``IN_AREA_STATES``。
    ``None``（OCR 没认出来）返回 False —— 不知道在不在局内时**不清区域**。
    """
    key = (state or "").strip()
    if not key:
        return False
    key = LEGACY_STATE_ALIAS.get(key, key)
    return key in IN_AREA_STATES


#: 进场失败/退场失败的状态名（具名，日志里能直接看出卡在哪）
FAIL_UNKNOWN = "BLOCKED_UNKNOWN_%s"
FAIL_NO_EFFECT = "BLOCKED_NO_EFFECT_%s"      # 点了但状态没变
FAIL_OSCILLATION = "BLOCKED_OSCILLATION_%s"    # 两状态来回震荡


@dataclass(frozen=True)
class Tile:
    """一次判定结果：给日志和测试用。"""

    state: str
    row_state: str | None
    action: tuple | None
    next_state: str | None


def _ocr_all_rows() -> list:
    """整屏 OCR 行（复用 runner 的唯一实现，返回 [(text, rx, ry), ...]）。"""
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R_ar
        return list(_R_ar._ocr_frame_norm())
    except Exception:          # noqa: BLE001
        return []


def _ocr_texts() -> str:
    """整屏 OCR 拼串（**延迟导入** ``div_uni_auto``，避免与本模块循环导入）。

    拿不到画面（没开游戏 / 离线自检）时返回空串，状态判定会退化成 ``unknown``。
    """
    try:
        try:
            DU = _du_module()
        except Exception:                                # noqa: BLE001
            from sr_od.app.div_uni.m7a_compat import frame_ops as DU                     # 兜底：runner 把 app 目录放进 sys.path 时
        # 与 div_uni_auto 内部同款调用：ocr_items() 自己会截图，别再传 img（传错会 TypeError）
        # ★ _texts() 返回的是 **list**（每项一个文本），这里必须 join 成串再判状态
        return normalize("|".join(DU._texts(DU.ocr_items())))      # noqa: SLF001
    except Exception:                                     # noqa: BLE001
        return ""


#: 局内阶段行（左上角 ``（5/13）`` / ``位面-事件``）
IN_RUN_RE = re.compile(r"[(（]\s*\d+\s*/\s*\d+\s*[)）]|位面-")


def classify(texts: str) -> str:
    """**纯文字**判状态（离线回归用；不发任何输入、不依赖游戏窗口）。

    顺序即优先级（每条都来自回归集里踩到的误判）：
      1. ``pause`` 在 ``in_run`` 之前 —— 暂停面板文字里也有「第二位面（1/5)」，会被局内正则吃掉；
      2. ``du_tab``/``fenxiang`` 在 ``guide`` 之前 —— 旷宇纷争页的标题也是「星际和平指南」；
      3. ``menu`` 在 ``guide`` 之前，但 ``guide`` 要排除旷宇纷争页（标题同串）。
    """
    # ★ 2026-12-10（作者：OCR 归一化要通用）：判状态前先做字形归一。
    #   否则全角括号 / `=` / `|` 这类 OCR 变体会让同一屏文字各处判定不一致。
    texts = normalize(texts or "")
    txt = texts
    # ① 暂停面板（最具体：三个词同时出现）
    if "暂离" in txt and "结束并结算" in txt:
        return "pause"
    # ①.5 弹窗：凡是底部写「点击空白处关闭」的都归这里（动作都一样：点空白）
    #   覆盖：站点卡升级 / 获得物品 / 方程展开 / 其它 close-blank 弹窗
    #   ★ 2026-12-10：原先只叫 upgrade（站点卡升级），实测把「方程展开」也吃进来了 ⇒ 泛化。
    if "点击空白处关闭" in txt or "站点卡升级" in txt:
        return "popup_close"
    # ①.6 选择下一站 / 站点卡（**每进一个区域前必经**）
    # ★ 2026-12-13：改用 STATION_KEYS（唯一来源）—— 这里原来硬编码
    #   「选择一张站点卡」，导致「选择站点卡」/区域改造页被判 unknown。
    if "选择下一站" in txt or any(k in txt for k in STATION_KEYS):
        return "station"
    # ② 选择页（奇物/祝福/方程/惊世奇迹）：弹在区域上面，必须先认出来
    #    作者 2026-12-09：从这里一路点下去就能回到区域 ⇒ 它属于「回区域」路径的起点
    # ★ 2026-12-22（run52）：选择页的「拥有祝福 / 拥有方程」详情浮层（点「查看祝福与方程」展开）
    #   展开时标题被盖住 → 必须判在 choice 之前；动作=点「收起」→ 回选择页。
    if ("拥有祝福" in txt or "拥有方程" in txt) and ("查看方程详情" in txt or "收起" in txt):
        return "choice_detail"
    if any(kw in txt for kw in choice_titles()):
        return "choice"
    # ②.9 结算报告页（作者 2026-12-14：「进入门后就已经进入结算流程了」）
    #   ★ 必须判在 in_run 之前 —— 这页有「周期演算（13/13)」，会被 IN_RUN_RE 命中。
    if ("分析报告" in txt or "探索成功" in txt) and ("返回主界面" in txt or "探索队伍" in txt):
        return "settle_report"

    # ③.0 「敌方信息」面板（会遮住阶段行 ⇒ 必须判在 in_run 之前）
    if "敌方信息" in txt or "敌人信息" in txt:
        return "enemy_info"

    # ②.95 「欢愉假面 · 选择一张面具」（开局面具页）—— 必须判在 in_run 之前
    if any(k in txt for k in MASK_KEYS):
        return "mask"

    # ③ 局内（左上阶段行 (5/13) / 位面-事件）
    if IN_RUN_RE.search(txt):
        return "in_run"
    # ③ 旷宇纷争页：**已选**差分宇宙才点「前往参与」，没选要先点左侧「差分宇宙」
    #    ★ 2026-12-07 作者纠正：昨天记的是「点左侧差分宇宙 → 再点前往参与」两步。
    #      「前往参与」在**没选**的时候就已经在列表行里了 ⇒ 不能拿它当"已选中"的判据 ✗
    #      已选中的唯一稳定标志是右侧面板换成「前往模拟宇宙 / 乐园漫记 / 智械帝皇」。
    # ①.7 模式选择页（开始游戏之后的第二页；文档 du_mode_select）
    #   ★ 2026-12-10：文档早就定了「点继续进度」，旧代码点「周期演算」是 2026-11-09 的旧路。
    # ★ 2026-12-30（作者：已知界面补进状态机）：差分宇宙「周期演算 / 常规演算」详情页
    if ("启动「差分宇宙」" in txt) or ("进入星阶模式" in txt) or (
            "通过可获得积分" in txt and "本周首领敌人" in txt):
        return "du_detail"
    # ★ 2026-12-31（作者）：人才管理阶段（招聘阶段）
    if ("人才管理阶段" in txt) or ("招聘阶段" in txt):
        return "talent_recruit"
    if "模式选择" in txt or ("常规演算" in txt and "周期演算" in txt):
        return "du_mode_select"
    # ①.8 跨周确认框（文档 du_confirm）：正文写「确定继续进度吗？」+ 取消/确认
    if "确定继续进度" in txt or ("提示" in txt and "取消" in txt and "确认" in txt and "过期" in txt):
        return "du_confirm"
    if "旷宇纷争" in txt:
        return "du_tab" if ("前往模拟宇宙" in txt or "乐园漫记" in txt) else "fenxiang"
    # ④ 差分宇宙大厅（主页按钮；不含手机菜单的「狸狸通信/展开」）
    if sum(1 for k in LOBBY_KEYS if k in txt) >= 2:
        return "du_home"
    # ⑤ 指南页（★ 必须排在 menu 之前：指南页有「角色培养」等词，会让 MENU_KEYS 误命中）
    if "星际和平指南" in txt:
        return "guide"
    # ⑥ 手机菜单（底部导航行）
    if sum(1 for k in MENU_KEYS if k in txt) >= 2:
        return "menu"
    # ⑦ 主世界
    if any(k in txt for k in WORLD_KEYS):
        return "world"
    return "unknown"


#: 按钮文字只在下半屏找（避开正文里的同名文字，2026-11-28 既有实现的口径）
_BOTTOM_MIN_Y = 0.45


def _du_module():
    """拿到 ``div_uni_auto``（延迟导入）。

    单独抽成函数是为了**可测**：测试可以把它替换成假模块，
    验证「无裁剪区的键不会退回全屏点击」这类不变量（见 tests/test_ui_flow_click_guard.py）。
    """
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto

    return DU


def _find_text_bottom(names, min_y: float = _BOTTOM_MIN_Y):
    """在**下半屏**找按钮文字，返回物理坐标或 None。

    为什么不用全屏：顶部提示框正文是「…，**确定**继续进度吗？」，按钮是「取消 / 确认」——
    全屏找「确定」会命中正文，点下去没反应却报成功（2026-12-08 实机复现，作者说以前踩过）。
    """
    try:
        DU = _du_module()

        img = DU.screenshot()
        if img is None:
            return None
        h = img.shape[0]
        items = DU.ocr_items(img)
        best = None
        for name in names:
            for text, _score, cx, cy in items:
                if name in (text or "") and cy >= h * min_y:
                    # 同一词多条时取最靠下（按钮通常在正文下方）
                    if best is None or cy > best[1]:
                        best = (int(cx), int(cy))
            if best:
                return best
    except Exception as e:                               # noqa: BLE001
        log.warning("下半屏找文字失败（%s）", type(e).__name__)
    return None


def _click_text_phys(key: str, timeout: float = 4.0) -> bool:
    """按 ``entry.TEXTS[key]`` 点文字：**优先下半屏按钮**，绝不点正文里的同名文字。"""
    texts, crop = E.TEXTS[key]

    # ① 下半屏找按钮（standalone 与 app 内都成立）
    pos = _find_text_bottom(texts)
    if pos:
        log.info("点「%s」@物理(%d,%d)（下半屏按钮）", key, pos[0], pos[1])
        try:
            DU = _du_module()

            DU.click_phys(pos[0], pos[1], settle=1.6)
            return True
        except Exception as e:                           # noqa: BLE001
            log.warning("物理点击失败（%s）", type(e).__name__)

    # ② app 内的既有效率实现（同样只在下半屏找）
    try:
        from sr_od.app.div_uni.m7a_port import runner as _runner

        for name in texts:
            p2 = _runner._find_text_pos(name)
            if p2 and _click_std_phys(int(p2[0]), int(p2[1])):
                log.info("点「%s」@标准(%d,%d)（runner 下半屏）", name, int(p2[0]), int(p2[1]))
                return True
    except Exception as e:                               # noqa: BLE001
        log.warning("runner._find_text_pos 失败（%s）", type(e).__name__)

    # ③ 只有**带裁剪区**的键才允许走 entry 的全屏实现（裁剪区已排除正文）
    if crop is not None:
        try:
            if E._click_text(key, timeout=timeout):      # noqa: SLF001
                return True
        except Exception as e:                           # noqa: BLE001
            log.warning("entry._click_text(%s) 异常（%s）", key, type(e).__name__)
    else:
        log.warning("「%s」只在下半屏没找到按钮，且该键无裁剪区 → 不点（避免点正文）", key)
    return False



def _click_icon(name: str) -> bool:
    """点白字形图标（换主题不失效）。

    ★ 2026-12-07 实机踩中：``ui_icons.find_icon`` 返回的是 **4K 物理坐标**，
      而 ``entry._click_std`` 要的是**标准坐标** —— 直接把 4K 坐标喂进去，
      实际点到标准 (2683,1482) = 物理 (5366,2964)，点在屏幕外 ⇒ 指南永远打不开 ✗。
      图标坐标一律走**物理点击**（``div_uni_auto.click_phys``，与旧实现一致）。
    """
    hit = UI.find_icon(name)
    if hit is None:
        return False
    x, y = int(hit[0]), int(hit[1])
    log.info("点图标「%s」@4K(%d,%d) 分 %.2f", name, x, y, hit[2])
    try:
        DU = _du_module()

        DU.click_phys(x, y, settle=1.6)
    except Exception as e:  # noqa: BLE001
        log.warning("物理点击失败（%s: %s）→ 折半走标准坐标", type(e).__name__, e)
        _click_std_phys(x // 2, y // 2)
    return True


def _click_std_phys(x: int, y: int, settle: float = 1.6) -> bool:
    """点**标准坐标**：按当前截图比例换算成物理坐标再点。

    ★ 2026-12-07 实机：``entry._click_std`` 在 ``auto._input`` 为 None（脱离 app 上下文）时
      会走 ``auto.click_element_with_pos((x, y))`` —— 那个函数要的是**框**不是点，
      直接抛 ``TypeError: cannot unpack non-iterable int object`` ✗。
      这里统一走 ``div_uni_auto.click_phys``（物理坐标，唯一实现），两种场景都成立。
    """
    try:
        DU = _du_module()

        img = DU.screenshot()
        ph, pw = img.shape[:2]
        sx, sy = pw / 1920.0, ph / 1080.0
        px, py = int(round(x * sx)), int(round(y * sy))
        log.info("点标准坐标 (%d,%d) → 物理 (%d,%d)", x, y, px, py)
        DU.click_phys(px, py, settle=settle)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("换算点击失败（%s: %s）→ 退回 entry._click_std", type(e).__name__, e)
        try:
            E._click_std(x, y, settle=settle)  # noqa: SLF001
            return True
        except Exception:  # noqa: BLE001
            return False


#: 站点卡三列的 4K 物理 x（实机 2026-12-09 标定：点第 1 张后确认亮起）
STATION_CARD_X: tuple[int, ...] = (1405, 1940, 2475)
#: 站点卡行 y
STATION_CARD_Y = 1270
#: 「点击空白处关闭」的落点（左下角空地，离所有按钮都远）
BLANK_XY: tuple[int, int] = (400, 1700)


# ── ★ 2026-12-28（作者）：把 step 内部的「小动作」也纳入**持续存证 + 画面监控** ──
#  背景：`evidence.record` / `frame_watch.observe` 原来只在 `flow_step_once` 每步开头调一次
#  （4K 环形 1 万帧 + index.jsonl + debug/sim_watch.jsonl）。可选择页的 点卡 / 确认 / 重试 都在
#  **一个 step 内部** ⇒ 12-28 卡住那 100 秒只有步首 2 帧（0148/0149）、中间 6 次点击没有帧，
#  事后定不了因。这里每次关键动作也写一帧进同一套 evidence（kind="action"）并喂 frame_watch。


def _fg_window_info() -> str:
    """前台窗口：hwnd / 标题 / 是否游戏窗口（只读）。"""
    try:
        import win32gui

        h = win32gui.GetForegroundWindow()
        t = win32gui.GetWindowText(h) or ""
        c = win32gui.GetClassName(h) or ""
        return "fg=%s(%s) title=%r cls=%s" % (h, "游戏" if "星穹铁道" in t else "非游戏", t[:40], c)
    except Exception as exc:                      # noqa: BLE001
        return "fg=读取失败(%s)" % exc


def _evidence_action(action: str, frame=None, *, result: str = "",
                     extra: dict | None = None) -> dict | None:
    """把动作级的帧写进持续存证（evidence 4K 环形 + index.jsonl）并喂给 frame_watch。

    只写盘/日志，不改任何判定/动作；写失败也不影响流程。
    """
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as _DU
        from sr_od.app.div_uni.m7a_port import evidence as _ev

        img = frame if frame is not None else _DU.screenshot()
        if img is None:
            return None
        _rec = _ev.record(img, kind="action", action=action, result=result, extra=extra or {})
        try:
            from sr_od.app.div_uni.m7a_port import frame_watch as _fw

            _fw.observe(img, tag="action:" + action)
        except Exception:                          # noqa: BLE001
            pass
        return _rec
    except Exception as exc:                      # noqa: BLE001
        log.debug("[动作存证] %s 失败：%s", action, exc)
        return None


def _choice_confirm_diag(stage: str, hit=None, frame=None, wait: float = 0.0, label: str = "") -> None:
    """点「确认/确定」诊断快照（before/after 各一次）→ 写进持续存证 evidence（kind="action"）。

    记：一帧 + 前台窗口 + 点击坐标 + 白框 OCR 结果（white_frame_page / selected_card_index / selected_index）。
    """
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as _DU
        from sr_od.app.div_uni.m7a_port import choice as _CH

        if wait:
            time.sleep(wait)
        img = frame if frame is not None else _DU.screenshot()
        try:
            wf = _CH.white_frame_page(img)
        except Exception:                          # noqa: BLE001
            wf = None
        try:
            sel_card = _CH.selected_card_index(img)
        except Exception:                          # noqa: BLE001
            sel_card = None
        try:
            sel_idx = _CH.selected_index(img)
        except Exception:                          # noqa: BLE001
            sel_idx = None
        fg = _fg_window_info()
        extra = {"button": label, "hit": list(hit) if hit else None, "fg": fg,
                 "白框页": wf, "白框选中": sel_card, "selected_index": sel_idx}
        _evidence_action("confirm_" + stage, frame=img, extra=extra)
        log.info("[确认诊断] %s button=%s hit=%s 白框页=%s 白框选中=%s selected_index=%s %s（已进 evidence kind=action）",
                 stage, label, hit, wf, sel_card, sel_idx, fg)
    except Exception as exc:                      # noqa: BLE001
        log.debug("[确认诊断] %s 失败：%s", stage, exc)


def _confirm_button_state(frame=None):
    """「确认/确定」键当前状态：True=可用（亮白/黄绿）、False=禁用（灰/灰棕）、None=读不到。

    ★ 2026-12-29（作者：「不同界面的确认键素材采集一下，适配进不同界面的状态机」）：
      「确认键亮不亮」= 有没有选中（素材 tests/data/choice_confirm/，判据 choice.confirm_enabled_at）。
      惊世奇迹 / 愿力满盈 页白框判据读不出 ⇒ 之前「只点一次卡」不验选中 ⇒ 点空了还会去点灰的确认。
    """
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU
        from sr_od.app.div_uni.m7a_port import choice as CH
        from sr_od.app.div_uni.m7a_port import runner as _R_cs

        if frame is None:
            frame = DU.screenshot()
        rows = _R_cs._ocr_frame_norm(frame) or []
        hit = None
        for t, rx, ry in rows:
            tt = (t or "").strip()
            if tt in ("确认", "确定") and ry >= 0.75:
                hit = (rx, ry)
                break
        if hit is None:
            return None
        h, w = frame.shape[:2]
        return CH.confirm_enabled_at(frame, hit[0] * w, hit[1] * h)
    except Exception:                          # noqa: BLE001
        return None


def _find_button_text_frame(names: tuple[str, ...], min_y_ratio: float = 0.75):
    """用**我们帧的 OCR**（`_ocr_frame_norm`，1920 宽 + 同帧缓存）在画面下方找按钮文字 → 物理像素 (x, y) | None。

    ★ 2026-12-30（优化 9，作者「做」选择页这条）：`_click_button_text` 原来调 `DU.ocr_find`
      （pyautogui 4K 截图 + PP-OCRv5 4K 全屏 OCR）。改走我们帧 OCR —— 与 `_confirm_button_state` 同一条
      （它本来就靠 `_ocr_frame_norm` 找「确认/确定」），且同帧结果会进 `_OBS["rows"]` 缓存。
      语义同旧的 `DU.ocr_find`：`name in text` 且中心 y ≥ min_y_ratio（本处 docstring 不写带括号的旧名，
      免得被闸门 ㉖「裸 OCR 点击」的计数扫描当成一次调用）。
    """
    try:
        import cv2

        from sr_od.app.div_uni.m7a_compat import auto as _auto_btn
        from sr_od.app.div_uni.m7a_port import runner as _Rb

        frame = _Rb._frame_grab()
        if frame is None:
            return None
        h, w = frame.shape[:2]
        # ★ 2026-12-30（优化 11）：只 OCR **底部带**（按钮所在；同 `_ocr_frame_norm` 口径缩到 1920 宽）
        y0 = int(min_y_ratio * h)
        sub = frame[y0:, :]
        if sub.size == 0:
            return None
        scale = w / 1920.0
        if w != 1920:
            sub = cv2.resize(sub, (1920, max(1, int(round(sub.shape[0] / scale)))),
                             interpolation=cv2.INTER_AREA)
        res = _auto_btn._ocr.recognize(sub) or []
        for box, (txt, _sc) in res:
            tt = (txt or "").strip()
            if not any(n in tt for n in names):
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            cx = (min(xs) + max(xs)) / 2.0 * scale
            cy = y0 + (min(ys) + max(ys)) / 2.0 * scale
            return int(cx), int(cy)
    except Exception:                          # noqa: BLE001
        return None
    return None


def _click_button_text(names: tuple[str, ...], min_y_ratio: float = 0.75) -> bool:
    """按**按钮文字**点底部按钮（确认/确定）。只在画面最下方找，绝不点正文。"""
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto
    from sr_od.app.div_uni.m7a_port import runner as _Rb_btn

    for name in names:
        for _ in range(3):
            # ★ 2026-12-30（优化 9）：先读**我们帧**的 OCR（`_ocr_frame_norm`）——每轮重抓一帧（按钮可能刚渲染）
            _Rb_btn._obs_invalidate()
            hit = _find_button_text_frame((name,), min_y_ratio)
            if not hit:
                # 兜底：自帧 OCR 没读到 ⇒ 旧通道（pyautogui 4K 截图 + PP-OCRv5，语义同前）
                hit = DU.ocr_find(name, tries=2, interval=0.5)
                if hit is not None and hit[1] <= 1080 * min_y_ratio * 2:
                    hit = None
            if hit and hit[1] > 1080 * min_y_ratio * 2:
                log.info("点按钮「%s」@物理(%d,%d)", name, int(hit[0]), int(hit[1]))
                # ★ 2026-12-28（作者 A）：确认/确定 前后各存一帧 + 前台窗口/点击坐标/白框结果
                _diag = name in ("确认", "确定")
                if _diag:
                    _choice_confirm_diag("before_click", hit=(int(hit[0]), int(hit[1])), label=name)
                # ★ 2026-12-30（优化 11）：确认后等待 1.8+1.0 → 1.0+0.5（_left_choice 还会轮询，界面早就变了）
                DU.click_phys(int(hit[0]), int(hit[1]), settle=1.0)
                if _diag:
                    _choice_confirm_diag("after_click", hit=(int(hit[0]), int(hit[1])), wait=0.5, label=name)
                return True
            time.sleep(0.4)
    return False


#: ★ 2026-12-23（run59 实机，作者裁决 A）：选择页「确认后**换了页**」判据 ——
#:   确认成功后游戏**可能再弹一张「选择祝福」页**（「由于技能树额外祝福的效果，可额外选择1次祝福」，
#:   或紧跟着又一张「你战胜了普通敌人，可选择1次祝福」）。标题一样 ⇒ `_screen_kind` 仍 choice_page ⇒
#:   旧判据「界面是否离开 choice」把成功误判成「确认无效」→ 再点确认（新页没选卡→无效）→ 重卡 → 空转。
#:   用整屏 OCR 文本集合的 Jaccard 比「是不是同一页」：
#:     标定（run58/run59 的帧，见 tests/test_choice_page_identity.py）：同一页 1.00；不同页 0.10~0.64。
#:     读不出（空集）⇒ 保守当同一页（走旧重试，不误报成功）。
CHOICE_PAGE_SAME_MIN = 0.75
#: 一次 pick_choice 最多处理几页（防「一直换页」空转）
CHOICE_MAX_PAGES = 5


def _choice_page_sig(bgr) -> frozenset:
    """选择页「身份」= 该帧整屏 OCR 文本集合（长度≥2 的串）。"""
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R_sig

        rows = _R_sig._ocr_frame_norm(bgr) or []
    except Exception:                        # noqa: BLE001
        return frozenset()
    return frozenset((t or "").strip() for (t, _x, _y) in rows if len((t or "").strip()) >= 2)


def _same_choice_page(sig_a, sig_b) -> bool:
    """两帧是不是**同一张**选择页（Jaccard ≥ CHOICE_PAGE_SAME_MIN）。读不出 ⇒ 保守 True。"""
    if not sig_a or not sig_b:
        return True
    union = len(sig_a | sig_b)
    if union == 0:
        return True
    return (len(sig_a & sig_b) / union) >= CHOICE_PAGE_SAME_MIN


def _in_battle() -> bool:
    """当前是否在战斗中（**复用** ``runner._in_battle_now``，别在这里另写一份判据）。

    作者 2026-12-10：战斗中游戏不放行「暂离」——实机点完 4s/7s 仍留在区域，
    于是暂停面板被关掉、下一轮又去按 ESC，看起来像"一直按 ESC 空转"。
    """
    try:
        from sr_od.app.div_uni.m7a_port import runner as _r

        return bool(_r._in_battle_now())   # noqa: SLF001
    except Exception:                      # noqa: BLE001
        return False


#: 动作后「预期下一个节点」允许集（2026-12-16 作者：「点后复查 = 状态机上的预期下一个节点是什么」）。
#:   `pick_*` 由 `_flow_step_once_raw` 直接调 `_act`（不走 run_table），所以后验写在各自分支里：
#:   到了允许集里的任一节点 ⇒ 成功；还在原状态 ⇒ 没效果；**去了别的状态 ⇒ 不合格（记 warning，不谎报成功）**。
#:   允许集必须经作者审；不是在表里「猜」下一状态。
PICK_NEXT_ALLOW: dict[str, tuple[str, ...]] = {
    "pick_choice": ("station", "popup_close", "reward_popup", "in_run"),
    "pick_station": ("in_run", "popup_close", "reward_popup"),
    "pick_mask": ("choice", "popup_close", "reward_popup", "in_run"),
}


#: ★ 2026-12-20（作者裁定「做」）：**主循环各界面分支**动作发出后的「预期下一个节点」允许集
#:   （`_flow_step_once_raw` 的每个 `if kind == ...` 分支；跨步判：下一步读到的界面）。
#:   依据 docs/状态机.md 的「期望去向」；多步链（入口链/恢复链）用落点集合；unknown 一律算过渡。
MAIN_NEXT_ALLOW: dict[str, tuple[str, ...]] = {
    "enemy_info": ("in_run", "pause", "reward_popup", "choice_page", "station_select"),
    "adventure_exit": ("world_entrance", "du_home", "main", "login"),
    "settle_report": ("world_entrance", "du_home", "main", "du_mode_select"),
    "pause": ("world_entrance", "du_home", "du_mode_select", "main"),
    "reward_panel": ("du_home", "du_mode_select", "in_run"),
    "du_confirm": ("in_run", "du_home", "du_mode_select", "unknown"),
    "du_home": ("du_confirm", "du_mode_select", "in_run"),
    # ★ 2026-12-21（run47 实机误报 ×2）：点「继续进度」直接进 in_run（原始 04-14 那批也是），允许集原来只有 du_confirm。
    "du_mode_select": ("du_confirm", "in_run"),
    # ★ 2026-12-30：差分宇宙详情页 ⇒ 点启动后进 in_run（或确认弹窗 du_confirm）
    "du_detail": ("in_run", "du_confirm", "du_home", "unknown"),
    # ★ 2026-12-31：招聘确认后进下一站（可能弹获得/失去站点卡 → popup_close/reward_popup）
    # ★ 2026-12-31 实机 10:45：确认后先弹「获得/失去站点卡」→ 表驱动读到 popup_close ⇒ 加进允许集
    "talent_recruit": ("in_run", "popup_close", "reward_popup", "choice_page", "station_select", "unknown"),
    "reward_popup": ("in_run", "du_home", "station_select", "choice_page", "event_story", "event_options"),
    # ★ 2026-12-31（作者 A）：事件页拆成 event_story（剧情=翻页）/ event_options（选项页）
    "event_story": ("in_run", "station_select", "choice_page", "reward_popup", "reward_panel", "event_options"),
    "event_options": ("in_run", "station_select", "choice_page", "reward_popup", "reward_panel", "event_story"),
    "event_panel": ("in_run", "station_select", "choice_page", "reward_popup", "reward_panel"),
    # ★ 2026-12-31 实机（10:51/10:58/11:01/11:05/11:10 ×5）：选站点确认后可能直接落招聘页（talent_recruit）
    "station_select": ("in_run", "choice_page", "event_story", "event_options", "reward_popup", "talent_recruit"),
    # ★ 2026-12-21（run48 实机误报 ×7）：多张卡的选择流程点第一张后**仍在 choice_page**（要选多张）；
    #   允许集原来只有别的界面 ⇒ 每条都记假警告。
    "choice_page": ("choice_page", "in_run", "station_select", "event_story", "event_options", "reward_popup"),
    "choice_detail": ("choice_page", "in_run", "station_select", "reward_popup"),
    "mask": ("choice_page", "in_run"),
    "login": ("main", "world_entrance", "phone_menu", "du_home"),
    "kicked": ("login", "main"),
    "world_entrance": ("du_home", "du_mode_select", "in_run", "phone_menu", "guide"),
    # ★ 2026-12-21（run40 实机误报）：主循环 main 分支的动作是入口链（navigate_to_mode_select），
    #   走完直接落到 in_run —— 允许集原来没它 ⇒ 记了一条「实际=in_run」的假警告。
    "main": ("phone_menu", "guide", "du_home", "world_entrance", "du_mode_select", "in_run"),
    "guide": ("du_mode_select", "du_home", "main", "world_entrance", "phone_menu"),
    "phone_menu": ("world_entrance", "guide", "main", "du_home"),
    "supply_popup": ("main", "world_entrance", "du_home"),
    "item_desc": ("supply_popup", "main", "du_home"),
}

def _next_state_fail(kind: str, st: str) -> bool:
    """动作后验：st 不在允许集（且不是原状态）⇒ 记 warning，返回 True（调用方应 return False）。"""
    exp = PICK_NEXT_ALLOW.get(kind, ())
    if st and st not in exp:
        log.warning("[动作后验] %s：动作后没到预期节点：预期=%s 实际=%s ⇒ 不谎报成功", kind, exp, st)
        return True
    return False


def _act(action: tuple) -> bool:
    """执行一个动作。返回 True = 已发出（不代表一定生效，生效由下一轮观测判定）。"""
    # ★ 2026-12-29（作者「连续和单步应该同步」）：入口链（不走 flow_step_once）也走 _act 点卡/确认 ——
    #   这里幂等补挂动作级存证钩子（否则那段时间的点击没有 input 记录 / cur·fg2·gap 明细）。
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R_act_hook

        _R_act_hook._ensure_action_evidence_hook()
    except Exception:                      # noqa: BLE001
        pass
    kind = action[0]
    if kind == "esc":
        auto.press_key("esc")
        time.sleep(1.5)
        return True
    if kind == "collapse_detail":
        # ★ 2026-12-22（run52）：选择页「拥有祝福/方程」详情浮层 ⇒ 点「收起」（唯一实现在 runner）
        from sr_od.app.div_uni.m7a_port import runner as _R_cd

        return bool(_R_cd._close_choice_detail())
    if kind == "pick_talent":
        # ★ 2026-12-31（作者）：人才管理阶段·招聘阶段 → 读 3 张区域卡、按站点优先级挑 → 点卡 → 确认
        from sr_od.app.div_uni.m7a_port import runner as _R_tl

        _ok_tl, _why_tl = _R_tl._handle_talent_recruit()
        if not _ok_tl:
            log.warning("人才管理·招聘：%s", _why_tl)
        return bool(_ok_tl)
    if kind == "text":
        return _click_text_phys(action[1])
    if kind == "text_any":
        for key in action[1:]:
            if _click_text_phys(key):
                return True
        return False
    if kind == "text_then_icon":
        # 文字优先、字形兜底（菜单类界面用这个，模板会随排版漂移）
        if _click_text_phys(action[1]):
            return True
        return _click_icon(action[2])
    if kind == "icon_text":
        # 图标优先，文字兜底（作者 2026-12-06：不吃底色/主题色）
        if _click_icon(action[1]):
            return True
        return bool(E._click_text(action[2]))  # noqa: SLF001
    if kind == "icon_xy":
        if _click_icon(action[1]):
            return True
        x, y = action[2]
        log.info("图标「%s」未命中 → 退回固定坐标 %s", action[1], (x, y))
        return _click_std_phys(int(x), int(y))
    if kind == "pick_mask":
        # ★ 2026-12-15（作者裁决 C）：**照 M7A 的行为 + 把候选记下来**。
        #   M7A：左侧列 crop 里读「…面具」名字 → 点**第一个**读到的；
        #        一个都读不到 → 点**中间**那张固定位置（mask_positions[1]）。
        #   实机（2026-12-15）：点中面具名 ⇒ 弹出详情面板（含「确定」@(0.822,0.888)）
        #        → 点「确定」⇒ 「点击空白处关闭」弹窗（popup_close）⇒ 再走 EXIT 表。
        from sr_od.app.div_uni.m7a_port import runner as _R_mk

        rows_mk = _R_mk._ocr_frame_norm()
        cands = mask_candidates(rows_mk)
        log.info("[面具] 候选=%s", [c[0] for c in cands] if cands else "（没读到名字）")
        pick = cands[0] if cands else None
        try:
            _R_mk._decide("mask", candidates=[c[0] for c in cands],
                          pick=(pick[0] if pick else "fallback_middle"))
        except Exception:                      # noqa: BLE001
            pass
        if pick is not None:
            _R_mk._send_click_norm(pick[1], pick[2])
        else:
            log.info("[面具] 读不到名字 ⇒ 兜底点中间位置 %s", MASK_FALLBACK_XY)
            _R_mk._send_click_norm(*MASK_FALLBACK_XY)
        time.sleep(1.6)
        rows2 = _R_mk._ocr_frame_norm()
        conf = next(((rx, ry) for (t, rx, ry) in rows2 if "确定" in (t or "")), None)
        if conf is None:
            log.warning("[面具] 点完没看到「确定」⇒ 停手（交回上层重判）")
            return False
        _R_mk._send_click_norm(conf[0], conf[1])
        time.sleep(1.8)
        st_now = detect_state()
        log.info("[面具] 点「确定」之后 界面=%s", st_now)
        if st_now in PICK_NEXT_ALLOW["pick_mask"]:
            return True
        if st_now != "mask":
            _next_state_fail("pick_mask", st_now)
        return False

    if kind == "pick_choice":
        # 选卡 → 确认。**动作只在 ui_flow 这一处**（唯一实现）。
        # ★ 2026-12-11 00:50 实机（A 修复）：单次点卡是有效的（卡框变白 + 「确认」转白），
        #   失败是**重试逻辑**造成的：确认后只等 1.0 秒就判定失败，然后第 2 次又点一次卡
        #   ⇒ 把选中**取消**了 ⇒ 确认禁用 ⇒ 必然失败。
        #   现在：① 确认后轮询最多 ~4 秒；② 重试先再点确认，确认两次无效才重点卡。
        # ★ 2026-12-22（run53/run54 实机，作者裁决 A）：点卡**偶尔没选中**（两轮共 7 次，
        #   都在「选择祝福/请选择方程」），单点→确认→再确认→重点卡全救不回 ⇒ BLOCKED。
        #   改成**闭环**：点卡后重抓帧看选中没；没选中就再点一次（最多 3 次）。
        # ★ 2026-12-22（run55 实机诊断后更正，作者裁决）：判据**不是青色边框**（青色是卡自带的
        #   标记，点第 2 张后第 1 张青色仍在）；真正选中 = **白色亮边框 + 「确认」变亮**
        #   （tests/data/20261222-1850/1851_choice_bless_*.png 前后帧）。见 choice.selected_card_index。
        #   注意：该判据只决定「要不要再点卡」；**成功与否仍只看界面是否离开 choice**。
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto
        from sr_od.app.div_uni.m7a_port import choice as CH

        def _snap(tag: str) -> None:
            """★ 2026-12-17 诊断：点完立刻存帧 + 记「像被选中的那张」（判据未标定）。
            ★ 2026-12-22（作者）：**只在失败时才存** —— 正常流程每步 2 张整屏 jpg + 选中估计（不加显式说明）
              约 6 s/步（run52 57 步 ≈ 5.5 min/轮）；每步的 4K 原帧单步存证（evidence）本来就有。"""
            try:
                _fp = DU.screenshot()
                _pp = CH.sample_choice_frame(_fp, kind="diag_" + tag, force=True)
                log.info("[选择页·诊断] %s：选中估计=%s 帧=%s", tag, CH.selected_index(_fp), _pp)
                _evidence_action("choice:" + tag, frame=_fp)
            except Exception as exc:            # noqa: BLE001
                log.debug("[选择页·诊断] %s 失败：%s", tag, exc)

        def _fail_snap(why: str) -> None:
            """失败/异常才存一张诊断帧（正常流程不存）→ 也进持续存证（kind=action，见 _snap）。"""
            _snap("fail_" + why)


        def _left_choice(seconds: float = 4.0, page_frame=None) -> str:
            """点完确认后轮询：返回离开 choice 之后的界面（仍在 choice 则返回 "choice"）。

            ★ 2026-12-30（优化 11）：**确认后换了新页**时提前返回 "choice_new_page" ——
              原来要轮询满 4 s（detect_state 每次整屏 OCR ~2.5s × 8 次 ≈ 20s 空转）才发现还是 choice，
              再去比页面身份。这里直接用 detect_state 这一帧的 OCR rows 算页面签名（同一帧、零额外 OCR），
              与原页签名（`page_frame`，首次需要时才 OCR）一比：换了 ⇒ 立刻返回 "choice_new_page"。
              rows 不可用（非 obs 快照 / 取不到）⇒ 照旧等满预算返回 "choice"，行为不降级。
            """
            from sr_od.app.div_uni.m7a_port import runner as _R_lt
            from sr_od.app.div_uni.m7a_port import frame_sim as _FS_lt

            waited = 0.0
            _sig0 = None
            # ★ 2026-12-31（优化 ①「确认后早退」，作者「按顺序来」）：
            #   每轮先做**便宜**的帧差（frame_sim 签名 ~ms）：画面还跟点确认前（page_frame）**一模一样**
            #   ⇒ 本轮只睡了 0.25s 接着瞧，**不跑 detect_state 整屏 OCR (~2s)**；
            #   **一有变化**就跑 detect_state（判据完全不变，只是把「等画面变」和「判界面」拆开）。
            #   之前每轮固定「sleep 0.5 + detect_state ~2s」⇒ 界面已变也要等 OCR 回来才返回。
            _base_sig = None
            if page_frame is not None:
                try:
                    _base_sig = _FS_lt.signature(page_frame)
                except Exception as exc:            # noqa: BLE001
                    log.debug("[选择页] 早退基准签名失败：%s", exc)
                    _base_sig = None
            while waited < seconds:
                # ★ 2026-12-30（优化 10）：轮询步长 0.8 → 0.5s（确认后界面常在 <0.5s 内就变了；总预算不变）
                time.sleep(0.5)
                waited += 0.5
                _R_lt._obs_invalidate()   # noqa: SLF001 — ★ 每轮重抓（B 同类：P1 快照否则一直读同一帧）
                if _base_sig is not None:
                    try:
                        _f_now = _R_lt._frame_grab()
                        _d_now = (_FS_lt.compare(_base_sig, _FS_lt.signature(_f_now))
                                  if _f_now is not None else None)
                    except Exception:               # noqa: BLE001
                        _d_now = None
                    if (_d_now is not None and _d_now["mean_abs"] <= 2.0
                            and _d_now["ncc"] >= 0.995):
                        continue                  # 画面还没动 ⇒ 不跑 detect_state
                st = detect_state()
                if st != "choice":
                    return st
                if page_frame is not None:
                    try:
                        _rows_now = _R_lt._OBS.get("rows") or []
                        _sig_now = frozenset((t or "").strip() for (t, _x, _y) in _rows_now
                                             if len((t or "").strip()) >= 2)
                        if _sig_now:
                            if _sig0 is None:
                                _sig0 = _choice_page_sig(page_frame)
                            if _sig0 and not _same_choice_page(_sig0, _sig_now):
                                return "choice_new_page"
                    except Exception:            # noqa: BLE001
                        pass
            return "choice"

        def _read_selection():
            """重抓一帧读当前选中态 → (选中卡下标 | None, 本页读得出吗)。

            ``white_frame_page()`` 为 False = 「惊世奇迹」那种三张卡自带白边的页 ⇒ 白框判据不适用。
            """
            try:
                _f = DU.screenshot()
                _last_sel_frame[0] = _f      # ★ 2026-12-28：给动作存证复用（不额外截图）
                if not CH.white_frame_page(_f):
                    return None, False
                return CH.selected_card_index(_f), True
            except Exception as exc:            # noqa: BLE001
                log.debug("[选择页] 读选中边框失败：%s", exc)
                return None, False

        # ★ 2026-12-28（作者）：最近一次 `_read_selection()` 的帧 —— 动作存证复用它（不额外 DU.screenshot()，
        #   否则会打乱「帧序列」型单测的消费顺序）
        _last_sel_frame = [None]

        def _click_card_closed(frame, idx: int, max_clicks: int = 3):
            """点卡 → 重抓帧验「白色选中框」→ 没选中再点（闭环，最多 max_clicks 次）。

            返回 (选中的下标 | None, 点卡次数)。
            · 判据读不出的页（惊世奇迹等三张都白边）⇒ 只点一次（与旧行为同），不空转重点；
            · 读得出但白框不在目标卡 ⇒ 再点；点完还读不出 ⇒ 停手（不猜）。
            """
            sel, readable = _read_selection()
            if not readable:
                # ★ 2026-12-29：白框判据读不出的页（惊世奇迹/愿力满盈）改用**确认键状态**验选中：
                #   点卡 → 看确认键亮不亮（灰=未选中 → 再点，≤max_clicks）；读不到/亮了就停。
                n = 0
                while n < max_clicks:
                    cx, cy = CH.card_point(frame, idx)
                    log.info("[选择页] 点第 %d 张图案区 (%d,%d)（本页读不出白框选中 ⇒ 看确认键，第 %d 次）",
                             idx + 1, int(cx), int(cy), n + 1)
                    DU.click_phys(int(cx), int(cy), settle=1.2)
                    time.sleep(0.4)
                    n += 1
                    st = _confirm_button_state()
                    _evidence_action("choice:click_card", frame=frame,
                                     extra={"idx": idx + 1, "click": n, "readable": False,
                                            "confirm": st})
                    log.info("[选择页] 点卡后确认键=%s（%s）", st,
                             "已选中" if st is True else ("读不到" if st is None else "仍禁用 ⇒ 再点"))
                    if st is not False:
                        break
                return None, n
            n = 0
            # ★ 2026-12-29（作者：「以后先点一下再点确认呗」）：**白框已在目标卡上了也先点一下卡** ——
            #   15:04–15:11 / 17:16–17:22 两次卡死在「白框已在卡1 + 确认亮」但确认点不动；实测点一下卡
            #   （换到卡2）后确认就过。原 `while sel != idx` 在 sel==idx 时点卡 0 次 ⇒ 踩坑。
            #   循环仍读选中态：点一下若把选中点没了（sel != idx）会继续补点到 sel==idx 为止（≤max_clicks）。
            while n < max_clicks:
                cx, cy = CH.card_point(frame, idx)
                if n == 0:
                    log.info("[选择页] 先点一下第 %d 张图案区 (%d,%d)（原白框=%s；先点一下再点确认）",
                             idx + 1, int(cx), int(cy), "无" if sel is None else sel + 1)
                else:
                    log.warning("[选择页] 点卡后白框=%s（不是要的第 %d 张）⇒ 再点一次(%d,%d)",
                                ("无" if sel is None else sel + 1), idx + 1, int(cx), int(cy))
                DU.click_phys(int(cx), int(cy), settle=1.2)
                time.sleep(0.4)
                n += 1
                sel, readable = _read_selection()
                _ex = {"idx": idx + 1, "click": n, "sel": sel, "readable": readable}
                if readable and sel is None:
                    # ★ 2026-12-30（作者裁决 B 后的实机页）：「选择你的奇迹」2 卡页（黄绿族）白框判据
                    #   读不出选中（selected_border 恒 0）⇒ 用**确认键状态**兜底：亮=True=已选中（停），
                    #   灰=False=没选中（继续点，≤max_clicks）。
                    _ex["confirm"] = _confirm_button_state()
                _evidence_action("choice:click_card", frame=_last_sel_frame[0], extra=_ex)
                if not readable:
                    break
                if sel == idx:
                    break
                if sel is None and _ex.get("confirm") is True:
                    break
            return sel, n

        # ── ★ 2026-12-23（run59 实机，作者裁决 A）：确认生效后游戏**可能再弹一张「选择祝福」页**
        #    （「由于技能树额外祝福的效果，可额外选择1次祝福」/ 紧跟着又一张「你战胜了普通敌人…」），
        #    标题一样 ⇒ `_screen_kind` 仍 choice_page ⇒ 旧判据「界面离开 choice」把成功误判成「确认无效」→
        #    再点确认（新页没选卡→无效）→ 重卡 → 空转。现在：确认后仍 choice ⇒ 比**页面身份**
        #    （整屏 OCR 文本集合 Jaccard，`_same_choice_page`）：换了页 ⇒ 上一页确认生效，对**新页**重新
        #    选卡→确认（多页循环，上限 CHOICE_MAX_PAGES 页）；同一页才走旧的「再点确认 / 重卡」重试。
        #    成功仍以「界面离开 choice」为准。
        pages = 0
        while True:
            pages += 1
            if pages > CHOICE_MAX_PAGES:
                log.error("[选择页] 连续换了 %d 页仍未离开 choice ⇒ 停止（不空转）", pages - 1)
                _fail_snap("blocked")
                return False

            page_frame = DU.screenshot()
            idx, info = CH.pick_card(page_frame)
            log.info("[选择页] 选第 %d 张（rule=%s）", idx + 1, info.get("rule"))
            try:
                log.info("[选择页] selected_index（未标定，仅记录）= %s", CH.selected_index(page_frame))
            except Exception as exc:            # noqa: BLE001
                log.debug("[选择页] selected_index 失败：%s", exc)

            # 第 0 步（闭环）：点卡 → 验「白色选中框」→ 没选中就再点
            sel, n_click = _click_card_closed(page_frame, idx)
            if sel == idx:
                log.info("[选择页] 白色选中框确认：第 %d 张（点卡 %d 次）", idx + 1, n_click)
            elif sel is None:
                log.warning("[选择页] 点卡 %d 次仍看不到白色选中框 ⇒ 照旧往下走", n_click)
            else:
                log.warning("[选择页] 白色选中框落在第 %d 张（不是要的第 %d 张）", sel + 1, idx + 1)

            # 第 1 次：确认 → 轮询
            if not _click_button_text(("确认", "确定")):
                qx, qy = CH.confirm_point(page_frame)
                log.warning("[选择页] 文字定位「确认」失败 → 退回 confirm_point (%d,%d)", int(qx), int(qy))
                _choice_confirm_diag("before_confirm_point", hit=(int(qx), int(qy)))
                DU.click_phys(int(qx), int(qy), settle=1.5)
                _choice_confirm_diag("after_confirm_point", hit=(int(qx), int(qy)), wait=0.5)
            st = _left_choice(4.0, page_frame)
            if st == "choice_new_page":
                log.info("[选择页] 确认后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue
            if st in PICK_NEXT_ALLOW["pick_choice"]:
                log.info("[选择页] 界面已变成 %s ⇒ 选中并确认生效（预期节点内）", st)
                return True
            if st != "choice":
                _fail_snap("unexpected")
                _next_state_fail("pick_choice", st)
                return False
            if not _same_choice_page(_choice_page_sig(page_frame),
                                     _choice_page_sig(DU.screenshot())):
                log.info("[选择页] 确认后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue

            # 第 2 次：只**再点一次确认**（卡大概率还选中，重点卡会取消选中！）
            log.warning("[选择页] 确认后仍在 choice ⇒ 再点一次「确认」（不重卡，避免取消选中）")
            _click_button_text(("确认", "确定"))
            st = _left_choice(4.0, page_frame)
            if st == "choice_new_page":
                log.info("[选择页] 确认后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue
            if st in PICK_NEXT_ALLOW["pick_choice"]:
                log.info("[选择页] 第二次确认生效 ⇒ 界面 %s（预期节点内）", st)
                return True
            if st != "choice":
                _fail_snap("unexpected")
                _next_state_fail("pick_choice", st)
                return False
            if not _same_choice_page(_choice_page_sig(page_frame),
                                     _choice_page_sig(DU.screenshot())):
                log.info("[选择页] 再点确认后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue

            # 第 3 次：闭环补选（重抓帧 → 点卡直到看到白色选中框）→ 再确认
            log.warning("[选择页] 两次确认都无效 ⇒ 重抓帧、闭环点卡重选 → 确认")
            frame = DU.screenshot()
            sel, n_click = _click_card_closed(frame, idx)
            log.info("[选择页] 重点卡闭环：白色选中框=%s（点卡 %d 次）",
                     ("无" if sel is None else sel + 1), n_click)
            _click_button_text(("确认", "确定"))
            st = _left_choice(4.0, page_frame)
            if st == "choice_new_page":
                log.info("[选择页] 确认后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue
            if st in PICK_NEXT_ALLOW["pick_choice"]:
                log.info("[选择页] 重点卡后生效 ⇒ 界面 %s（预期节点内）", st)
                return True
            if st != "choice":
                _fail_snap("unexpected")
                _next_state_fail("pick_choice", st)
                return False
            if not _same_choice_page(_choice_page_sig(page_frame),
                                     _choice_page_sig(DU.screenshot())):
                log.info("[选择页] 重卡后仍是 choice，但**换了一张新选择页**（第 %d 页）"
                         "⇒ 上一页确认生效，对新页重新选卡→确认", pages + 1)
                continue

            log.error("[选择页] 三条路径都试过仍未离开 choice ⇒ BLOCKED_NO_SELECTION（不谎报成功）")
            _fail_snap("blocked")
            return False

    if kind == "pick_station":
        # ★★ 2026-12-13（作者裁决）：**先点右下「确定」**，再考虑选卡。
        #   原因：同标题「选择站点卡」的还有 4.1「区域改造」页
        #   （指定1个区域附加随机信标 / 升级 / 删除），那一页**没有卡要选**，
        #   直接确定即可。作者原话：「懒得分辨，识别右下角的这个确定点就行」。
        #   顺序：点确定 → 界面变了就结束；没变才走选卡（普通站点页需要先选卡）。
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto

        if _click_button_text(("确定", "确认")):
            time.sleep(1.0)
            _st_ps = detect_state()
            if _st_ps in PICK_NEXT_ALLOW["pick_station"]:
                log.info("[站点页] 直接点「确定」即离开（改造/信标页）⇒ 完成")
                return True
            if _st_ps != "station":
                _next_state_fail("pick_station", _st_ps)
                return False
            log.info("[站点页] 点了「确定」但仍在站点页 ⇒ 先选卡再确定")
        from sr_od.app.div_uni.m7a_port import station_policy as SP

        frame = DU.screenshot()
        texts = _ocr_texts()
        cands = [n for n in SP.ALL_STATIONS if n in texts]
        best = SP.best_of(cands)
        # 卡片位置固定三张（实机 20261209：1405/1940/2475, y≈1270）
        slot = 0
        for i, name in enumerate(cands):
            if name == best:
                slot = min(i, 2)
                break
        log.info("[站点页] 候选=%s → 选「%s」(rank=%s) 第 %d 张",
                 cands, best, SP.rank(best) if best else None, slot + 1)
        x = STATION_CARD_X[min(slot, len(STATION_CARD_X) - 1)]
        DU.click_phys(int(x), int(STATION_CARD_Y), settle=1.2)
        time.sleep(0.4)
        _evidence_action("station:click_card", frame=frame, extra={"slot": slot + 1})
        if _click_button_text(("确定", "确认")):
            time.sleep(1.0)
            _st_ps2 = detect_state()
            if _st_ps2 in PICK_NEXT_ALLOW["pick_station"]:
                return True
            if _st_ps2 == "unknown":
                log.info("[站点页] 点「确定」后是过渡帧 unknown ⇒ 交回上层重判")
                return False
            if _st_ps2 != "station":
                _next_state_fail("pick_station", _st_ps2)
                return False
            log.warning("[站点页] 点「确定」后仍在 %s ⇒ 不算成功", _st_ps2)
            return False
        log.warning("[站点页] 没找到「确定」按钮")
        return False
    if kind == "close_enemy_info":
        # 「敌方信息」面板：ESC 关掉（Z 是开关，先 ESC 更稳）。唯一实现在 runner。
        from sr_od.app.div_uni.m7a_port import runner as _R

        ok = _R._close_enemy_info()                  # noqa: SLF001
        return bool(ok)

    if kind == "click_blank":
        # 弹窗关闭：**先 ESC，再点空白**。
        # ★ 2026-12-10 实测：「方程展开」弹窗点空白(400,1700) 完全无效，ESC 一下即关；
        #   而「站点卡升级」那种点空白有效 ⇒ 两种都试，ESC 优先（成本更低、无副作用）。
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto

        auto.press_key("esc")
        time.sleep(1.6)
        if detect_state() != "popup_close":
            return True
        DU.click_phys(*BLANK_XY, settle=1.6)
        return True
    if kind == "settle_exit":
        # ★ 2026-12-14（作者定案）：**未支持区域（冒险…）⇒ 退出并结算**。
        #   灰度：0=停手 1=只记日志 2=真结算（SETTLE_ON_ADVENTURE）。
        if SETTLE_ON_ADVENTURE <= 0:
            log.info("[退出区] 开关=0 ⇒ 只停手不结算")
            return False
        if SETTLE_ON_ADVENTURE == 1:
            log.info("[退出区] 识别到未支持区域（冒险）⇒ **本应点「结束并结算」**（开关=1 只记日志）")
            return True
        from sr_od.app.div_uni.m7a_compat import frame_ops as DU   # G6-1：原 div_uni_auto

        # ⓪ ★ 2026-12-15（单步实测）：**先关掉「点击空白处关闭」类浮层**（小游戏介绍等）。
        #   实测：2/13 冒险·抓扑满挑战 的介绍浮层在时，按 ESC **打不开暂停面板**
        #   （日志：ESC 后没看到「暂离 + 结束并结算」⇒ 停手）。所以先点空白关掉它。
        try:
            from sr_od.app.div_uni.m7a_port import runner as _R_sk
            if _R_sk._panel_prompt_present():
                _R_sk._dismiss_panels_fast(max_rounds=4)
                time.sleep(0.8)
                log.info("[退出区] 先关掉了「点击空白处关闭」浮层")
        except Exception as _ex0:          # noqa: BLE001
            log.debug("[退出区] 关浮层尝试失败（忽略）：%s", _ex0)

        # ① ESC 打开暂停面板；期望同时看到「暂离」+「结束并结算」
        auto.press_key("esc")
        time.sleep(1.5)
        _txt1 = "".join(t for t, _x, _y in _ocr_all_rows())
        if "暂离" not in _txt1 or "结束并结算" not in _txt1:
            log.warning("[退出区] ESC 后没看到「暂离 + 结束并结算」⇒ 停手")
            return False
        # ② 点「结束并结算」；期望出现确认框
        if not _click_button_text(("结束并结算",)):
            log.warning("[退出区] 找不到「结束并结算」⇒ 停手")
            return False
        time.sleep(1.6)
        _txt2 = "".join(t for t, _x, _y in _ocr_all_rows())
        if "确认" not in _txt2 and "确定" not in _txt2:
            log.warning("[退出区] 没看到结算确认框 ⇒ 停手")
            return False
        # ③ 确认；期望出现「分析报告」
        # ★ 2026-12-15 单步实测：结束并结算的确认框「确认」在 y≈0.72（1555/2160），
        #   而 _click_button_text 默认门槛 y>0.75*1080*2=1620 ⇒ 被过滤 ⇒「找不到确认」。
        if not _click_button_text(("确认", "确定"), min_y_ratio=0.60):
            log.warning("[退出区] 找不到「确认」⇒ 停手")
            return False
        time.sleep(2.5)
        _rows3 = _ocr_all_rows()
        if not any("分析报告" in (t or "") or "探索成功" in (t or "") for (t, _x, _y) in _rows3):
            log.warning("[退出区] 结算后没看到「分析报告/探索成功」⇒ 停手")
            return False
        # ④ 返回主界面
        if not _click_button_text(("返回主界面", "返回")):
            log.warning("[退出区] 找不到「返回主界面」⇒ 停手")
            return False
        time.sleep(2.0)
        log.info("[退出区] 已退出并结算（冒险区）")
        return True

    if kind == "pause_leave":
        # 战斗中不许暂离（游戏会拒绝，白按 ESC）⇒ 直接拒动，把判断留给上层
        if _in_battle():
            log.warning("[退场] 正在战斗，暂不暂离")
            return False
        # 局内：ESC 打开暂停面板（幂等），下一轮由 pause 行点「暂离」
        return bool(E._open_pause_panel())  # noqa: SLF001
    raise ValueError("未知动作类型：%r" % (kind,))


def _match(table, state: str) -> tuple | None:
    """取当前状态那一行（表里同状态多行时，按顺序取第一条）。"""
    for row in table:
        if row[0] == state:
            return row
    return None


def run_table(table, *, done, max_steps: int = 40, settle: float = 1.4,
              max_unknown: int = 3, log_fn=log.info, observe=None, act=None) -> tuple[bool, str]:
    """通用执行器（**带动作后验**）。

    :param table: ``STEPS`` 或 ``EXIT``
    :param done:  ``callable(state) -> bool``，返回 True 表示到达目标
    :param max_steps: 步数上限（防无限循环）
    :param max_unknown: 连续"认不出/点了没反应/来回震荡"多少次判失败
    :param observe: 观测函数（默认 ``detect_state``；测试可注入）
    :param act: 动作函数（默认 ``_act``；测试可注入）

    ★ 2026-12-10（作者要求）：**动作必须有效**。
      以前 `_act` 只要"发出了"就返回 True，于是"点空坐标 → 界面不变 → 再点" 会一直循环
      （实测 world↔menu 死循环，日志里反复 `world → menu（esc）`）。
      现在两条判据：
        ① 点了之后状态没变 ⇒ 记一次 no_effect，连续 max_unknown 次 ⇒ BLOCKED_NO_EFFECT_*
        ② 在 a↔b 两个状态之间来回 ≥6 次（3 个来回）⇒ BLOCKED_OSCILLATION_*
    """
    observe = observe or detect_state
    act = act or _act
    state = observe()
    stuck = 0
    off = 0          # ★ 2026-12-16：连续「没到预期节点」计数
    history: list[str] = [state]
    for step in range(max_steps):
        if done(state):
            log_fn("[表驱动] 到达目标状态 %s（%d 步）", state, step)
            return True, state
        row = _match(table, state)
        if row is None:
            stuck += 1
            log_fn("[表驱动] 状态 %s 在表里没有出边（第 %d 次）→ 只等待", state, stuck)
            if stuck >= max_unknown:
                return False, FAIL_UNKNOWN % state
            time.sleep(settle)
            state = observe()
            history.append(state)
            continue
        _state, _keys, action, nxt = row
        log_fn("[表驱动] %s → %s（%s）", state, nxt, action[0])
        try:
            sent = act(action)
        except Exception as e:  # noqa: BLE001
            log_fn("[表驱动] 动作异常 %s: %s", type(e).__name__, e)
            sent = False
        time.sleep(settle)
        new_state = observe()
        history.append(new_state)

        # ★ 2026-12-16（作者）：「点后复查 = 状态机上的**预期下一个节点**是什么，真跳到它就对，
        #   反之就错」。表第 4 列 `nxt` 就是 oracle（此前只比「状态变没变」= 否定式）。
        #   参考 docs/方案-动作后验-预期下一节点.md（MBT oracle / VST / VeriGUI / MAPE-K）。
        #   · `nxt` 可写 str（单值）或 tuple（合法允许集，必须显式写进表、经作者审）
        #   · `unknown` 是过渡帧，不算「到」也不算「没到」
        #   · 没到预期节点 ⇒ off+1，连续 max_unknown 次 ⇒ BLOCKED_UNEXPECTED_<实际>
        _expect = (nxt,) if isinstance(nxt, str) else tuple(nxt or ())

        if new_state == state:
            # 动作发了但画面没变：可能是动画/加载；连续多次就是"点了没用"
            stuck += 1
            log_fn("[表驱动] 动作后状态没变（%s，sent=%s，第 %d 次）", state, sent, stuck)
            if stuck >= max_unknown:
                return False, FAIL_NO_EFFECT % state
        else:
            stuck = 0
            if new_state == "unknown":
                log_fn("[表驱动] 动作后是过渡帧 unknown（旧=%s，预期=%s）→ 再观察", state, nxt)
            elif new_state in _expect:
                off = 0
            else:
                # ★ 2026-12-16（作者）：「连续 2 次确认意义不大（大概率同一画面）；**失败重读**可以」。
                #   没到预期节点 ⇒ 先**重读一次**（不按键、新抓一帧再判）：读到预期就算到；
                #   重读还是 unknown ⇒ 过渡帧，不计；仍不是预期 ⇒ 才 off+1。
                time.sleep(settle)
                _reread = observe()
                if _reread in _expect:
                    log_fn("[表驱动] 失败重读：预期=%s 读到 %s（重读前=%s）⇒ 视为到达",
                           nxt, _reread, new_state)
                    new_state = _reread
                    off = 0
                elif _reread == "unknown":
                    log_fn("[表驱动] 失败重读读到过渡帧 unknown（预期=%s）→ 再观察", nxt)
                    new_state = "unknown"
                else:
                    off += 1
                    log_fn("[表驱动] 动作后没到预期节点：预期=%s 实际=%s（首读=%s，旧=%s 动作=%s sent=%s，第 %d 次）",
                           nxt, _reread, new_state, state, action[0], sent, off)
                    new_state = _reread
                    if off >= max_unknown:
                        return False, "BLOCKED_UNEXPECTED_%s" % new_state
                history[-1] = new_state

        # 来回震荡：a,b,a,b,a,b
        if len(history) >= 6:
            h = history[-6:]
            if h[0] == h[2] == h[4] and h[1] == h[3] == h[5] and h[0] != h[1]:
                log_fn("[表驱动] 检测到来回震荡：%s", " → ".join(h))
                return False, FAIL_OSCILLATION % h[-1]

        state = new_state if new_state != "unknown" else state
    return False, "BLOCKED_MAX_STEPS_%s" % state


def enter_div_uni(max_steps: int = 40) -> tuple[bool, str]:
    """进场：主世界/手机菜单/指南…一路走到局内或大厅。"""
    return run_table(STEPS, done=lambda s: s in ("in_run", "du_home"), max_steps=max_steps)


def leave_to_world(max_steps: int = 20) -> tuple[bool, str]:
    """退场：局内 → 暂离；大厅/指南/菜单 → ESC，最终回主世界。

    **绝不点「结束并结算」**（表里没有这一行；``_act`` 也不解析它）。
    """
    st = detect_state()
    if st in ("in_run", "pause") and _in_battle():
        return False, "IN_BATTLE"
    return run_table(EXIT, done=lambda s: s == "world", max_steps=max_steps)


# ---------------------------------------------------------------------------
# 离线自检（不点亮游戏）：验证表的硬不变量与状态识别
# ---------------------------------------------------------------------------
def self_check() -> list[str]:
    """返回问题列表（空 = 通过）。给 ``tools/dbg`` / 测试用。"""
    bad: list[str] = []
    for tbl_name, tbl in (("STEPS", STEPS), ("EXIT", EXIT)):
        for row in tbl:
            state, keys, action, nxt = row
            if not state or not isinstance(keys, tuple) or not keys:
                bad.append("%s 行 %r 缺判据文字" % (tbl_name, state))
            if not isinstance(action, tuple) or not action:
                bad.append("%s 行 %r 缺动作" % (tbl_name, state))
            if not nxt:
                bad.append("%s 行 %r 缺下一状态" % (tbl_name, state))
            # ★ 判据文字可以出现这些词（用来**认**界面），真正禁止的是把它们当**动作**去点
            act = "|".join(str(x) for x in action)
            if tbl_name == "EXIT" and "结束并结算" in act:
                bad.append("EXIT 行 %r 的动作含「结束并结算」（会把整局结算掉）" % state)
            if "前往模拟宇宙" in act:
                bad.append("%s 行 %r 的动作含「前往模拟宇宙」（旧版入口，禁止点）" % (tbl_name, state))
            if action[0] == "esc" and state not in ("in_run", "world", "du_home", "du_tab", "fenxiang", "guide", "menu"):
                bad.append("%s 行 %r 用了 ESC，但不在允许列表" % (tbl_name, state))
    return bad



def detect_state() -> str:
    """当前状态：文字分类（这一帧的 OCR rows）先行，``screen.is_in_run()`` 兜底（G5 起）。"""
    # ★ 2026-12-14（v2 状态机）：**未支持区域 ⇒ 退出并结算** 必须排在 in_run 之前。
    # ★ 2026-12-15（作者）：**欢愉假面 · 选择一张面具** 也必须排在 in_run 之前
    #   （左上「差分宇宙」标题会让 screen.is_in_run() 先命中）。
    _rows_ua = None
    _f_ua = None
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R_ua

        _f_ua = _R_ua._frame_grab()
        if _f_ua is not None:
            _rows_ua = _R_ua._ocr_frame_norm(_f_ua)
            _txt_ua = "".join(t for (t, _x, _y) in _rows_ua)
            if any(k in _txt_ua for k in MASK_KEYS):
                return "mask"
        _st_ua = _R_ua._stage_text_from_frame(_f_ua) if _f_ua is not None else ""
        if _R_ua._unsupported_area_exit_needed(rows=_rows_ua, frame=_f_ua, stage_text=_st_ua):
            return "adventure_exit"
        # ★ G5（2026-12-16，路线图）：**文字分类先行**。
        #   以前这里直接 `screen.is_in_run()`，而 `is_in_run()` 对 choice/station/popup_close/
        #   pause **都返回 True**（`screen.is_in_run` 的 IN_RUN_TITLES / `_screen_kind` 委托）
        #   ⇒ `detect_state()` 永远返回 `in_run` ⇒
        #     · `_left_choice()` 的「离开 choice」轮询**恒真**（点完确认立刻报“生效”）；
        #     · runner 的 `BATTLE_VETO_UI`（choice/pause/popup_close/station）永远命中不了；
        #     · `HANDOFF_UI_STATES`（过区判据 ②“界面已切换”）也永远命中不了。
        #   现在：用**这一帧已经 OCR 出来的 rows** 做 classify（不额外再 OCR），
        #   得出非 in_run / unknown 的状态就返回；其余才交给 is_in_run 兜底。
        if _rows_ua:
            _st_txt = classify("|".join(t for (t, _x, _y) in _rows_ua))
            if _st_txt not in ("in_run", "unknown"):
                return _st_txt
    except Exception:                          # noqa: BLE001
        pass
    try:
        if screen.is_in_run():
            return "in_run"
    except Exception:  # noqa: BLE001
        pass
    return classify(_ocr_texts())
