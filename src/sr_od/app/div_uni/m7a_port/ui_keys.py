# -*- coding: utf-8 -*-
"""界面判据唯一来源（2026-12-13 作者裁决 A）。

## 为什么需要这个模块

今天（12-13）连续踩了 **5 次**同一类坑：同一个界面的判据写在多个地方，
改了一处、漏了另一处 ⇒ 界面被判成 unknown ⇒ 流程卡死。

| 事故 | 改到的 | 漏掉的 |
|---|---|---|
| 「选择站点卡」被判 unknown | `STEPS/EXIT` 表 | `classify()`、`_screen_kind()` |
| 事件页被当选卡页 | — | `_handle_choice_page` 标题空也点 |
| 门 = 招财猫招牌 | — | 粉色判据没走模板校核 |

## 规则

1. 本模块**零依赖**（不 import 任何项目模块），谁都能引；
2. 界面关键词一律从这里取，**不许**在 `if ... in <文本>` 里裸写字面量；
3. 新增界面 → 在这里加一组常量 → 各模块引用（闸门 ㉘ 会检查）。

## 措辞变体的来源（都是真机踩出来的）

* `STATION`：2026-11-08 实测这屏标题是「选择站点卡」（少「一张」）；
  4.1「乐园漫记」的**区域改造**页（指定1个区域附加随机信标 / 升级 / 删除）也是同一标题。
* `STATION_NEXT`：过区后弹「选择下一站」。
* `PAUSE_LEAVE`：暂停面板固定有「暂离」「结束并结算」两个按钮。
* `POPUP_CLOSE`：底部「点击空白处关闭」（站点卡升级/获得物品/方程展开都归它）。
* `CONTINUE`：跨周确认弹窗正文含「确定继续进度」（点「确认」= 继续玩过期存档）。
* `MODE_SELECT`：模式选择页标题「模式选择」，页内卡片「常规演算 / 周期演算」。
* `GUIDE`：手机菜单 → 指南页标题「星际和平指南」。
"""
from __future__ import annotations

#: 站点卡页（含 4.1 区域改造页；三种措辞都认）
STATION: tuple[str, ...] = ("选择一张站点卡", "选择站点卡", "站点卡")

#: 过区后「选择下一站」
STATION_NEXT: tuple[str, ...] = ("选择下一站",)

#: 暂停面板（局内 ESC）
PAUSE_LEAVE: tuple[str, ...] = ("暂离",)

#: 「结束并结算」—— **只用于识别"这是暂停面板"，绝不许点击**
SETTLE_FORBIDDEN: tuple[str, ...] = ("结束并结算",)

#: 底部「点击空白处关闭」类弹窗
POPUP_CLOSE: tuple[str, ...] = ("点击空白处关闭",)

#: 跨周确认弹窗（点「确认」= 继续进度）
CONTINUE: tuple[str, ...] = ("确定继续进度",)

#: 模式选择页
MODE_SELECT: tuple[str, ...] = ("模式选择",)
#: 模式选择页里的卡片名
MODE_CARDS: tuple[str, ...] = ("常规演算", "周期演算")

#: 指南页
GUIDE: tuple[str, ...] = ("星际和平指南",)

#: 旷宇纷争页（差分宇宙入口）
FENXIANG: tuple[str, ...] = ("旷宇纷争",)

#: 局内阶段行正则（`（9/13）第二位面-首领` / `位面-事件`）
IN_RUN_PATTERN: str = r"[（(]\d+/\d+[)）]|位面-"

#: 全部常量名（闸门用）
ALL_KEYS: tuple[str, ...] = (
    "STATION", "STATION_NEXT", "PAUSE_LEAVE", "POPUP_CLOSE",
    "CONTINUE", "MODE_SELECT", "MODE_CARDS", "GUIDE", "FENXIANG",
)


def any_in(text: str, keys: tuple[str, ...]) -> bool:
    """``text`` 里是否含 ``keys`` 中任意一个（判据标准写法）。"""
    t = text or ""
    return any(k in t for k in keys)
