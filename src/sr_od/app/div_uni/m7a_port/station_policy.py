# -*- coding: utf-8 -*-
"""站点优先级表的**唯一实现**（作者 2026-12-01 定稿）。

作者原话给的是从高到低的顺序：

    空白，商店，战斗，精英，奇遇，铸造，财富，奖励，事件，遭遇

 ⇒ 越靠前越优先（"省事"优先：空白/商店最省，事件/遭遇最耗）。
 ⇒ **首领、休整是固定区域**，不能靠优先级挑 —— 出现时只能选它们。

为什么单独成模块：
    代码里原来有三张互相矛盾的表（`m7a_compat/config.py` 的 DEFAULT_STATION_PRIORITY、
    `runner.PORTAL_PREFER`、旧脚本 `div_uni_auto.AREA_RANK`）。作者这次给了明确顺序，
    以此为准；其它地方一律从这里派生，不再各自维护。
"""

from __future__ import annotations
from sr_od.app.div_uni.m7a_port.ocr_text import normalize

#: 站点优先级（**从高到低**）。索引越小越优先。
STATION_PRIORITY: tuple[str, ...] = (
    # 2026-12-02（作者裁定）：「异常」排在「遭遇」之后（最不优先）
    # ★ 2026-12-18（作者，常规演算·星阶模式实机）：新增区域类型「转化」——
    #   区域说明「在这个区域中尽可能战胜更多波次的敌人…」⇒ 是**战斗类**；
    #   作者裁定「先暂时把优先级放在战斗前面」⇒ 排 商店 之后、战斗 之前。
    #   证据：选择下一站页 `debug/shots/station_zhuanhua_1118.png`（单卡「等级1 转化」）。
    "空白", "商店", "转化", "战斗", "精英", "奇遇", "铸造", "财富", "奖励", "事件", "遭遇", "异常",
    # ★ 2026-12-14（作者裁定）：「冒险」排在**异常之后**（最不优先）。
    #   它此前**完全不在表里** ⇒ rank() 落到兜底 12，与"首领/休整"同分，
    #   而且选卡代码根本没读卡面文字（见 runner._pick_station 旧实现），
    #   所以 2/13 被盲选进「冒险」区、又没人会处理 ⇒ 原地耗 70 分钟。
    "冒险",
)

#: 固定区域：出现时只能选它们（不参与优先级比较）
FIXED_STATIONS: tuple[str, ...] = ("首领", "休整")

#: 全部可选站点类型（优先级表 + 固定区域）
ALL_STATIONS: tuple[str, ...] = STATION_PRIORITY + FIXED_STATIONS


def rank(name: str) -> int:
    """优先级序号（越小越优先）。未知类型排最后。"""
    key = (name or "").strip()
    if key in STATION_PRIORITY:
        return STATION_PRIORITY.index(key)
    return len(STATION_PRIORITY) + 1


def score(name: str) -> int:
    """分数（越大越优先，便于和旧 `PORTAL_PREFER` 的语义对接）。"""
    return len(STATION_PRIORITY) - rank(name)


def is_fixed(name: str) -> bool:
    """是不是固定区域（首领/休整）。"""
    return (name or "").strip() in FIXED_STATIONS


def best_of(candidates) -> str | None:
    """从候选里挑最优：固定区域优先（它们"只能选"），其余按优先级。"""
    # ★ 2026-12-10：卡名先做字形归一（OCR 会把「战」读成「战汇」之类），再按优先级比。
    candidates = [normalize(c) for c in (candidates or [])]
    cands = [c for c in (candidates or []) if (c or "").strip()]
    if not cands:
        return None
    fixed = [c for c in cands if is_fixed(c)]
    if fixed:
        # 首领 > 休整（两者都必须选，先到先得时按表内顺序）
        fixed.sort(key=lambda c: FIXED_STATIONS.index(c.strip()))
        return fixed[0]
    return min(cands, key=rank)


#: 兼容旧名（历史代码用 `PORTAL_PREFER` 的"越大越优先"语义）
PORTAL_PREFER = {name: score(name) for name in STATION_PRIORITY}
