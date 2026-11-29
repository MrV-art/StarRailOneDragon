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
    # ---- 转视角（不是方向键，但同样要收敛）----
    # 作者 2026-11-29 明确的三条：
    #   ① 打完怪找门**允许转视角**：开怪时面向怪物，打完朝向可能已不朝前；
    #   ② 事件区**允许转视角**：事件可能左右各一个，交互完一个要转视角找第二个/找门；
    #   ③ 其它情况门都在视野内：允许**微调视角把门移到视野中心**，
    #      但**不允许"视野里没有门却转视角搜索"** —— 那种情况重置位置更高效。
    "turn_camera_search_door_after_battle": {
        "allowed": True,
        "max_turns": 8,
        "note": "打完怪找门：开怪会使朝向不再朝前 ⇒ 允许转一圈搜索",
    },
    "turn_camera_search_event": {
        "allowed": True,
        "max_turns": 8,
        "note": "事件区：左右可能各一个事件；交互完一个要转视角找下一个/找门",
    },
    "turn_camera_center_door": {
        "allowed": True,
        "max_turns": 2,
        "note": "门已在视野内时，允许小幅微调把门移到视野中心",
    },
    "turn_camera_search_enemy": {
        "allowed": False,
        "note": "战斗区怪一定在初始位置正前方 ⇒ 不靠转视角找怪",
    },
    "turn_camera_search_no_target": {
        "allowed": False,
        "note": "视野里没有门/事件却转视角搜索 ⇒ 禁止，重置位置更高效（作者）",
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
