# -*- coding: utf-8 -*-
"""**离线仿真台**：不连游戏，跑真实的判定/状态机代码。

作者 2026-11-30：「把离线仿真测试搭起来，不然每次调试都得实机泡半天」

分工（三层，各管一段）：

| 层 | 管什么 | 用什么验 |
|---|---|---|
| A 识别→状态 | OCR 文字 → `_screen_kind()` 判对界面 | `tests/test_ui_states.py`（真实截图，跑真 OCR） |
| **B 状态→动作→状态** | **`_reset_position_closed` / `_exit_door_strict` 的分支、动作次数、终止条件** | **本文件（下面这些 Fake 类）** |
| C 实时性能 | 每步耗时 | `tools/dbg/*_test.py` 里的延迟审计 |

B 层做法：把"屏幕长什么样"换成一张**文字表**，把"发键/点击"换成**记录器**，
然后让**真实的** `_screen_kind` / `_click_reset_button` / `_reset_position_closed` 跑在上面。
这样"点了正文而不是按钮""ESC 按了 61 次""卡在 unknown"这类 bug 全都能离线复现。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

#: 每个状态：屏幕上的文字 (text, rx, ry)。坐标取自实机 OCR（见 docs/设计意图.md 与截图）
STATE_ROWS: dict[str, list[tuple[str, float, float]]] = {
    "in_run": [("(10/13)第三位面-奖励", 0.10, 0.03), ("状态效果", 0.86, 0.10)],
    # ★ 2026-12-14：敌方信息面板（按 Z 弹出的敌人详情）；实测帧 tests/data/enemy_info_panel.png
    "enemy_info": [("敌方信息", 0.08, 0.19), ("详情", 0.20, 0.19), ("第1波", 0.42, 0.21)],
    # ★ 2026-12-15：欢愉假面 · 选择一张面具（开局面具页）
    "mask": [("差分宇宙", 0.07, 0.05), ("欢愉假面", 0.06, 0.06),
             ("选择一张面具", 0.50, 0.55), ("敷衍面具", 0.25, 0.825)],
    # ★ 2026-12-14：未支持区域（冒险）—— 阶段行带「冒险」+ 进度数字
    "adventure_exit": [("冒险", 0.09, 0.03), ("(2/13)", 0.06, 0.03)],
    # ★ 2026-11-30 实机 OCR（按 F 进入事件界面后抓到的真实文字与坐标）
    "reward_popup": [
        ("获得物品", 0.50, 0.12),
        ("点击空白处关闭", 0.50, 0.93),
    ],
    # ★ 2026-12-31（作者 A）：事件页拆状态 —— event_story（剧情文本页，无 ❇/无确定）/ event_options（有 ❇ 选项）
    "event_story": [("差分宇宙", 0.074, 0.046), ("事件", 0.067, 0.072),
                    ("模拟宇宙", 0.722, 0.509),
                    ("你走进阴暗的档案资料馆，库存史料散发出腐朽的气息", 0.821, 0.543),
                    ("事件", 0.109, 0.876), ("一抹色彩", 0.142, 0.906)],
    "event_options": [("差分宇宙", 0.074, 0.046), ("事件", 0.067, 0.072),
                      ("模拟宇宙", 0.722, 0.509), ("❇选项一", 0.80, 0.34),
                      ("❇选项二", 0.80, 0.57), ("确定", 0.886, 0.642)],
    "pause": [("差分宇宙·周期演算", 0.79, 0.05), ("第三位面(1/4)", 0.79, 0.58),
              ("暂离", 0.703, 0.831), ("结束并结算", 0.725, 0.909)],
    "world_entrance": [("差分宇宙", 0.50, 0.62), ("UID:100004014", 0.05, 0.97)],
    "main": [("UID:100004014", 0.05, 0.97), ("任务", 0.02, 0.10)],
"station_select": [("差分宇宙", 0.07, 0.05), ("选择下一站", 0.08, 0.07),
                    ("选择一张站点卡", 0.50, 0.22), ("商店", 0.54, 0.70),
                    ("确定", 0.60, 0.89)],
"choice_page": [("差分宇宙", 0.07, 0.05), ("愿力满盈", 0.08, 0.07),
                ("选择你的奇迹", 0.50, 0.13), ("确认", 0.55, 0.90)],
"kicked": [("提示", 0.50, 0.38),
           ("账号已经在其它设备登录，此设备账号被强制下线", 0.50, 0.49),
           ("确认", 0.51, 0.62)],
    "login": [("点击进入", 0.50, 0.95), ("公告", 0.96, 0.05),
              ("设置", 0.96, 0.12), ("退出", 0.96, 0.25)],
    "du_home": [("乐园漫记", 0.10, 0.10), ("差分宇宙", 0.05, 0.05),
                ("开始游戏", 0.826, 0.891)],
    # ★ 模式选择页：这是**真实存在**的第二页（点「开始游戏」之后），
    #   它只显示「继续进度」。注意：真实 _screen_kind 对它的判定也是 du_home
    #   （整帧含"继续进度"关键词），所以这里用独立状态只是为了仿真迁移精确。
    "du_mode_select": [("常规演算", 0.30, 0.50), ("周期演算", 0.60, 0.50),
                ("继续进度", 0.306, 0.699)],
    # ★ 2026-12-30：差分宇宙「周期演算/常规演算」详情页（点卡之后那页；实机 16:52 帧）
    "du_detail": [("差分宇宙：乐园漫记", 0.60, 0.12), ("通过可获得积分", 0.62, 0.18),
                  ("本周首领敌人", 0.60, 0.56), ("启动「差分宇宙」", 0.83, 0.83)],
    # ★ 2026-12-31：人才管理阶段·招聘阶段（实机帧 3303_100919 OCR 行）
    "talent_recruit": [("差分宇宙", 0.073, 0.046), ("人才管理阶段", 0.091, 0.073),
                       ("招聘阶段，请选择一个区域", 0.499, 0.126), ("战斗", 0.242, 0.514),
                       ("财富", 0.499, 0.515), ("铸造", 0.756, 0.514), ("确认", 0.495, 0.897)],
    # ★ 真实 OCR 会把按钮读成 "✕ 确认"（带图标）—— 精确匹配会点不到，这里按真实写法喂进去
    "du_confirm": [("提示", 0.50, 0.45),
                   ("当前存档非本周演算进度，进度所在玩法已过期", 0.50, 0.53),
                   ("积分，确定继续进度吗？", 0.50, 0.58),
                   ("取消", 0.45, 0.62), ("✕ 确认", 0.608, 0.621)],
    "phone_menu": [("商店", 0.80, 0.30), ("好友", 0.85, 0.30), ("委托", 0.90, 0.30),
                   ("背包", 0.80, 0.40)],
    # ★ 2026-12-22（run52）：选择页的「拥有祝福/拥有方程」详情浮层（点「查看祝福与方程」展开）
    "choice_detail": [("拥有祝福", 0.04, 0.04), ("查看方程详情", 0.93, 0.04),
                      ("拥有方程", 0.04, 0.16), ("收起", 0.95, 0.29)],
    "unknown": [],
}

#: 状态迁移表：(当前状态, 动作) -> 下一个状态。动作形如 ("key","esc") / ("click","暂离")
TRANSITIONS: dict[tuple[str, str], str] = {
    ("in_run", "key:esc"): "pause",
    ("in_run", "key:f"): "event_story",
    ("event_story", "click:▼"): "event_story",
    ("event_story", "click:选择"): "event_options",
    ("event_story", "key:esc"): "in_run",
    ("event_options", "click:选项"): "event_options",
    ("event_options", "click:确定"): "event_story",
    ("event_options", "click:选完出奖励"): "reward_popup",
    ("event_options", "key:esc"): "in_run",
    ("reward_popup", "click:blank"): "in_run",
    ("pause", "key:esc"): "in_run",
    ("pause", "click:暂离"): "world_entrance",
    ("world_entrance", "key:f"): "du_home",
    # 重启游戏（外部动作）⇒ 回到登录页；这是真实世界唯一进 login 的途径
    ("in_run", "restart_game"): "login",
    ("in_run", "server_kick"): "kicked",   # 被顶下线（服务端事件）
    ("in_run", "open_station"): "station_select",
    ("station_select", "click:确定"): "in_run",
    ("in_run", "open_choice"): "choice_page",   # 过门后弹「选择你的奇迹」
    ("choice_page", "click:确认"): "in_run",
    ("kicked", "click:确认"): "login",
    ("login", "click:点击进入"): "main",
    ("main", "key:esc"): "login",
    ("main", "open_menu"): "phone_menu",   # 大世界 ESC 打开手机菜单（G1 2026-12-15）
    ("login", "key:esc"): "in_run",
    ("du_home", "click:开始游戏"): "du_mode_select",      # 进到模式选择页
    ("du_mode_select", "click:继续进度"): "du_confirm",
    ("du_mode_select", "click:周期演算"): "du_detail",
    ("du_detail", "click:启动「差分宇宙」"): "in_run",
    ("station_select", "talent"): "talent_recruit",
    ("talent_recruit", "click:确认"): "in_run",
    ("du_mode_select", "key:esc"): "du_home",
    ("du_confirm", "click:确认"): "in_run",
    ("du_confirm", "click:取消"): "du_home",
    ("phone_menu", "key:esc"): "world_entrance",
    # ★ 2026-11-30 与 docs/状态机.md 对齐补充的出边（缺一条就"某个状态出不来"）
    ("pause", "click:暂离"): "world_entrance",
    ("world_entrance", "key:esc"): "phone_menu",      # 世界里按 ESC 打开手机菜单
    ("du_home", "click:继续进度"): "du_confirm",      # 主界面直接能看到继续进度时
    ("reward_panel", "click:X"): "du_home",           # 积分奖励面板右上角 X
    # ★ 2026-12-14：结算报告页（13/13 进门后系统自动结算）⇒ 点「返回主界面」回世界。
    #   作者原话：「在进入门后就已经进入结算流程了」⇒ 不需要暂停面板那套。
    ("settle_report", "click:返回主界面"): "world_entrance",
    ("enemy_info", "key:esc"): "in_run",             # 面板关掉就回局内
    ("in_run", "open_mask"): "mask",              # 开局/新一局 → 选择一张面具
    ("mask", "click:确定"): "choice_page",     # 选面具 → 详情确定 → 去选方程
    ("in_run", "area:冒险"): "adventure_exit",   # 进到未支持区域
    ("adventure_exit", "key:esc"): "world_entrance",  # 退出并结算（sim 简化：回世界）
    ("in_run", "key:z"): "enemy_info",               # 按 Z 看敌人详情（会遮阶段行）
    ("guide", "click:差分宇宙"): "du_mode_select",     # 指南 → 差分宇宙 → 前往参与
    ("unknown", "tick"): "in_run",                    # unknown 是**过渡态**：等待后自行稳定
    # ★ 2026-12-22（run52）：选择页「拥有祝福/方程」详情浮层 ↔ 收起
    ("choice_page", "open_detail"): "choice_detail",
    ("choice_detail", "click:收起"): "choice_page",
}


#: 某个状态下"存在哪些可点按钮"——用来抓"点了不存在的按钮/点了正文"这类 bug
STATE_BUTTONS: dict[str, set[str]] = {
    "pause": {"暂离", "结束并结算"},
    "du_home": {"开始游戏", "继续进度"},
    "du_confirm": {"确认", "取消"},
    "du_mode_select": {"继续进度"},
    "du_detail": {"启动「差分宇宙」"},
    "talent_recruit": {"确认"},
    "phone_menu": set(),
    "world_entrance": set(),
    "in_run": set(),
    "event_story": set(),
    "event_options": {"确定"},
    "unknown": set(),
}


class FakeGame:
    """假游戏：状态 + 记录动作 + 按 TRANSITIONS 迁移。"""

    def __init__(self, state: str = "in_run", max_steps: int = 400):
        self.state = state
        self.actions: list[str] = []
        self.max_steps = max_steps
        self.over_budget = False

    # --- 给被测代码用的接口 ---
    def rows(self, bgr=None):
        return list(STATE_ROWS.get(self.state, []))

    def key(self, name: str, up: bool = False) -> bool:
        if up:
            return True
        self._record(f"key:{name}")
        return True

    def click(self, rx: float, ry: float) -> bool:
        # 点击落在哪个按钮上：取最近且距离阈值内的按钮
        best, best_d = None, 1e9
        for btn in STATE_BUTTONS.get(self.state, set()):
            for (t, bx, by) in STATE_ROWS.get(self.state, []):
                # ★ 真实 OCR 会把按钮读成 "✕ 确认"（带图标）⇒ 用**包含**判定，
                #   归一化成规范按钮名（"确认"），否则仿真会以为"点了但界面没变"。
                if btn in t:
                    d = abs(bx - rx) + abs(by - ry)
                    if d < best_d:
                        best, best_d = btn, d
        if best is not None and best_d <= 0.12:
            self._record(f"click:{best}")
        else:
            self._record(f"click:@{rx:.3f},{ry:.3f}")
        return True

    def _record(self, action: str):
        self.actions.append(action)
        if len(self.actions) > self.max_steps:
            self.over_budget = True
            return
        nxt = TRANSITIONS.get((self.state, action))
        if nxt:
            self.state = nxt

    # --- 统计 ---
    def count(self, prefix: str) -> int:
        return sum(1 for a in self.actions if a.startswith(prefix))


def install(monkey=None, game: FakeGame | None = None):
    """把 runner 的输入/屏参替换成假游戏。返回 (game, restore)。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    game = game or FakeGame()
    saved = {}

    def _patch(name, value):
        saved[name] = getattr(R, name)
        setattr(R, name, value)

    _patch("_ocr_frame_norm", game.rows)
    _patch("_ocr_line", lambda crop: "")
    _patch("_send_key_raw", game.key)
    _patch("_send_click_norm", game.click)
    _patch("_ensure_foreground", lambda: True)
    _patch("_frame_grab", lambda: None)
    _patch("_decide", lambda *a, **k: None)
    # ★ 2026-12-15：**把泄漏到真实屏幕的判据也堵上** ——
    #   `_screen_kind()` 里这几处走 `auto`（= 真机的 1080 截图 + OCR）：
    #     `_enemy_info_open()`（真机 OCR 顶部 25%）、`_f_prompt()`（真机 FindWindow 提示）
    #   仿真没打桩它们 ⇒ 每次 `_screen_kind` 都真去 OCR 真屏幕（~1s/次），
    #   8 秒的 reset timeout 就时灵时不灵（2026-12-15 10:43 实测：修好 4K 截图后红了）。
    #   仿真里它们应当是"没有"。缺了 AI 就漏了这层隔离。
    _patch("_enemy_info_open", lambda: False)
    _patch("_f_prompt", lambda: False)
    # ★ 2026-12-18（run30「暂离点空」= 面板淡入没完成）：仿真没有淡入动画 ⇒ 一律「就绪」。
    _patch("_wait_pause_panel_ready", lambda *a, **k: True)
    _patch("_pause_panel_ready", lambda *a, **k: True)
    # ★ 让仿真**毫秒级**跑完：把轮询间隔与动作间隔压到 0（真实值 0.18s / 0.8s）
    _patch("RESET_POLL", 0.0)
    _patch("RESET_ACTION_GAP", 0.0)
    _patch("_receipt", lambda *a, **k: None)

    def restore():
        for k, v in saved.items():
            setattr(R, k, v)

    return game, restore
