# -*- coding: utf-8 -*-
"""方向键（走位）策略表 —— **作者 2026-11-29 逐条确认**，代码只能按这张表走。

由来：差分宇宙调试里反复出现"莫名其妙走到角落卡死"。作者的规则是
**非必要不要按方向键**：只有"有明确目标 + 有可观测停止判据"的场景才允许走位。

作者确认原文要点：
  · A1 门在远处时才需要走 —— **F 提示只在贴近时出现**，所以必须走近；
  · A2 **攻击距离因角色而异** ⇒ 用「攻击 → 小幅向前」循环尝试；
  · A3 事件区：有事件画框需要交互掉，才能开门；
  · A4 商店区：**门默认睁眼，不需要和商人交互，直接走到门**；
      奖励区与事件区类似（有画框要交互掉）；
  · B1 脱困：侧移/后退**最多 3 次**；
  · B3 扶梯是装饰**走不了**；楼梯可以走（门在高处时），但**不需要特殊处理**，
       楼梯不高、门可以正常识别；
  · C 禁止：清场后找门时走位、找不到门后的巡逻/扫场、战斗结束后"朝名牌走"、
       没有任何判据支撑的"换位置再试"。
"""

from __future__ import annotations

#: 允许的场景：键 = 场景 id，值 = 约束
MOVE_POLICY: dict[str, dict] = {
    # A1 进区域/重置后走向出口门
    "approach_door": {
        "allowed": True,
        "stop_when": "F 提示标签=随意门",
        "max_seconds": 20.0,
        "note": "门在远处时 F 提示不出现，必须走近；一旦出现立刻停并按 F",
    },
    # A2 战斗区逼近敌人：攻击 → 小幅向前 循环
    "approach_enemy": {
        "allowed": True,
        "stop_when": "阶段行变化（进入战斗）",
        "step_seconds": 0.4,
        "max_steps": 10,
        "blind_walk_seconds": 20.0,
        "on_fail": "reset_position",
        "note": "战斗区**必须向前盲走**（怪可能在远处、名牌不显示，作者 2026-11-29）；"
                "盲走预算 20 秒，期间每 0.1s 查名牌；"
                "差分宇宙的怪**站着不动**（作者 2026-11-29），所以前进必然有效；"
                "10 步仍不成功 ⇒ 重置位置重来（作者选 a）",
    },
    # A3 事件区走向事件画框
    "approach_event": {
        "allowed": True,
        "stop_when": "F 提示标签=事件",
        "max_seconds": 20.0,
        "note": "事件画框必须交互掉才能开门；奖励区同理",
    },
    # A4 商店区：门默认睁眼，直接走过去
    "approach_shop_door": {
        "allowed": True,
        "stop_when": "F 提示标签=随意门",
        "max_seconds": 25.0,
        "note": "商店不需要和商人交互，直接走到门",
    },
    # B1 脱困
    "unstick": {
        "allowed": True,
        "max_times": 3,
        "step_seconds": 0.4,
        "note": "被挡后侧移/后退最多 3 次（仅门/事件路径；战斗区不会撞墙）",
    },
    # B3 楼梯：可以走，不需要特殊处理
    "climb_stairs": {
        "allowed": True,
        "max_seconds": 8.0,
        "note": "楼梯不高、门可正常识别，不需要专门逻辑；扶梯是装饰、走不了",
    },
    # ---- 以下禁止 ----
    "cleared_roam": {
        "allowed": False,
        "note": "清场后找门只允许 转视角/按F/重置位置（转一圈必然有门）",
    },
    "patrol_search": {
        "allowed": False,
        "note": "找不到门后的巡逻/扫场会走进角落卡死",
    },
    "walk_to_dead_enemy": {
        "allowed": False,
        "note": "战斗结束后朝名牌走没有意义（怪已死）",
    },
    "blind_reposition": {
        "allowed": False,
        "note": "没有任何判据支撑的'换个位置再试'就是盲走",
    },
}


# ===================== 转视角策略（两级，作者 2026-11-29 定稿） =====================
# 作者要求把"允许转视角"分成**两个等级**，不能混：
#   · FINE   （微调居中）：门**已经在视野内**，只是不在中心 ⇒ 只允许小幅微调
#   · SEARCH （旋转搜索）：门**不在视野内**，允许转一圈去找
# 混用的后果：本该微调时转了一大圈（把门甩出视野），或该重置时在原地空转。
TURN_FINE = "fine"
TURN_SEARCH = "search"
TURN_PROBE = "probe"       # 只用于"读区域名/看一下"的固定小角度探测

#: 两级转视角的物理参数（幅度用 `_turn_camera` 的 dx_ratio 表示，0.14≈45°）
TURN_PARAMS: dict[str, dict] = {
    # 微调=**PI 闭环**（作者 2026-11-29：用 PI 控制闭环就好）
    #   e = 门中心 - 画面中心（px）；out = kp*e + ki*∫e
    #   条件积分（|e|>tol 且未饱和才累积）防 windup；符号翻转时积分减半（抑制超调）
    TURN_FINE: {"dx_ratio": 0.05, "max_iter": 14, "tol_px": 60,
                # kp/ki 由离线仿真定：环路增益 ≈ 1.7*kp ⇒ kp>0.58 会振荡；取 0.50 留裕度
                "kp": 0.50, "ki": 0.15, "i_clamp_px": 900.0, "kp_decay": 0.7,
                "note": "PI 闭环：比例项快速收敛 + 积分项消除稳态偏差；条件积分防 windup"},
    # ★★ 2026-11-30（作者裁定 B）：**参数唯一源**。
    #   以前这里写 0.62(=74.4°，注释还错写成 45°)，而门那条链实际用的是
    #   `_search_step_deg = 9.0 / _search_steps = 80`（硬编码在 `_search_two_rounds` 里）
    #   ⇒ 同一个"搜索"有两套参数、两个实现。现在统一成门的真实值：
    TURN_SEARCH: {"dx_ratio": 9.0 / 120.0, "max_steps": 80,
                  "note": "搜索：9°/步 × 80 步 = 720°（两圈）；命中即停"},
    # 固定小角度探测（读区域名等），只此一处定义
    TURN_PROBE: {"dx_ratio": 20.0 / 120.0, "note": "探测：20°/步，用于读区域名/看清画面"},
}

#: 场景 → 允许哪一级
TURN_POLICY: dict[str, dict] = {
    # 打完怪找门：开怪会让朝向偏离正前方 ⇒ 需要**搜索级**
    "after_battle_find_door": {
        TURN_FINE: True, TURN_SEARCH: True,
        "note": "开怪时面向怪物，打完朝向可能已偏离 ⇒ 允许转一圈搜索",
    },
    # ★★ 2026-11-30 作者裁定：**首次搜索只允许 FINE**。
    #   「刚进区域」时事件一定在正前方一排，大步 SEARCH 会直接跳过它们；
    #   只有"交互完一个事件、还有剩余事件"时才允许 SEARCH（那是下一个 event_area_find_next）。
    "event_area_enter": {
        TURN_FINE: True, TURN_SEARCH: False,
        "note": "进区域首次搜索：只许小步微调（6°/步）扫 ±45°，不许 SEARCH 大步跳事件",
    },
    # 事件区：左右可能各一个事件 ⇒ 找下一个事件/找门需要**搜索级**
    "event_area_find_next": {
        TURN_FINE: True, TURN_SEARCH: True,
        "note": "事件可能左右各一个；交互完一个要转视角找下一个，最后找门",
    },
    # 门已在视野内：**只允许微调**，不允许搜索
    "door_in_view_center": {
        TURN_FINE: True, TURN_SEARCH: False,
        "note": "门已可见 ⇒ 只微调居中，不许转大圈把门甩出视野",
    },
    # 脱困：**只允许微调**（作者 2026-11-29 裁定）
    #   「只适用于中间有障碍物挡住一下这种情况脱困，不管掉头这种，还不如直接重置」
    #   ⇒ 掉头 180°（SEARCH 级）一律不许；被挡/脱不开就 _reset_position_closed 重来。
    "retreat_turn": {
        TURN_FINE: True, TURN_SEARCH: False,
        "note": "只用于被小障碍挡一下的微调脱困；掉头 180° 不许，宁可重置位置",
    },
    # 读区域类型时的 ±20° 探测（为了看清左上区域名，会转回来）
    "area_probe": {
        TURN_FINE: True, TURN_SEARCH: False,
        "note": "OCR 区域名时小幅左右探测，必须转回原朝向",
    },
    # 战斗区找怪：两级都不允许
    "battle_search_enemy": {
        TURN_FINE: False, TURN_SEARCH: False,
        "note": "战斗区怪一定在初始位置正前方",
    },
    # 视野里什么都没有：两级都不允许（重置位置更高效）
    "no_target_area": {
        TURN_FINE: False, TURN_SEARCH: False,
        "note": "视野无门/无事件却转视角搜索 ⇒ 不如重置位置",
    },
}


def turn_allowed(reason: str, scope: str) -> bool:
    """该场景是否允许**该等级**的转视角。未登记一律不允许（fail-closed）。"""
    rule = TURN_POLICY.get(reason)
    if not rule or scope not in (TURN_FINE, TURN_SEARCH):
        return False
    return bool(rule.get(scope))


def turn_params(scope: str) -> dict:
    """该等级的幅度与次数上限。"""
    return TURN_PARAMS.get(scope, {"dx_ratio": 0.0, "max_times": 0, "note": ""})


def move_allowed(reason: str) -> bool:
    """该走位理由是否被允许。未登记的理由一律**不允许**（fail-closed）。"""
    rule = MOVE_POLICY.get(reason)
    return bool(rule and rule.get("allowed"))


def describe() -> str:
    """人类可读的策略表（启动时可打印一次，便于核对）。"""
    lines = ["方向键策略表（作者 2026-11-29 确认）:"]
    for k, v in MOVE_POLICY.items():
        flag = "允许" if v.get("allowed") else "禁止"
        lines.append(f"  {k:20} {flag}  {v.get('note', '')}")
    return "\n".join(lines)
