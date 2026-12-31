# -*- coding: utf-8 -*-
"""一次性跑通「移植版差分宇宙」的胶水层 + 对上游流程的三处替换。

职责：
    1. 把 compat 层接到 OneDragon 控制器（帧 + 输入）
    2. 注册入口钩子，并由我们自己的流程把界面推到「能在其中跑 loop」的状态
    3. 交给移植来的 ``DivergentUniverse`` 跑
    4. 收尾：释放所有按键 + 断开桥接（异常路径也要走到）

三处方法替换（不改上游文件，调用时用 ``types.MethodType`` 挂上去）：
    * ``process_re_enter``      → ``_our_re_enter``           用我们验证过的入口续档
    * ``process_battle_stage``  → ``_our_battle_stage``       转身找怪 + 边走边打 + 走门
    * ``ensure_ready``                                       进局就绪编排

历史（写在这里避免后人重走）：
    v1 直走 3 秒找敌人名牌 —— 撞墙/顶门时一步不动 ⇒ 永远"未检测到敌对目标"
    v2 四方向扫场        —— 横移不改变朝向，敌人仍在侧后方 ⇒ 名牌不出现
    v3 转身扫描 + 边走边打 ✓ —— 实机 2026-11-23 21:30 / 22:02 两次成功接敌
    v4 走门 + 出口纪律    —— 打完仗要走进随意门阶段号才前进；
                             且 ``check_stage`` 只在阶段字符串变化时才调本函数，
                             所以每条出口都必须让阶段前进，否则主循环静默空转
    v5 系统搜门          —— 01:14 离线问诊（tools/m7a_oracle.py）证明：
                             卡住那帧 M7A 自己也说没门（door 0.53 / YOLO None），
                             所以问题不是识别，而是"没走过去找到门"

# !️ 本文件曾被"按位置拼接"的补丁脚本写成三份重复定义（Python 用最后一份，
   导致修了不生效）。以后改这里**先看文件里每个函数只出现一次**：
   ``Select-String -Pattern '^def ' runner.py`` 应无重名。
"""

from __future__ import annotations

import os
import re
import time
from typing import Optional

from sr_od.app.div_uni.m7a_port import ui_keys as _UK
from sr_od.app.div_uni.m7a_port.cues import CueSet, StateJudge
from sr_od.app.div_uni.m7a_compat import dbg as _dbg
from sr_od.app.div_uni.m7a_compat import log
from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
from sr_od.app.div_uni.m7a_port import entry
from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

#: 决策事件（dbg.decide）：没挂 session 时是 no-op，绝不影响流程。
#: 复盘时按 kind==decision 过滤，就能看到「在哪个门、依据什么、选了什么」。
_decide = _dbg.decide

# ---------------------------------------------------------------- 模板与裁剪
ENEMY_TEMPLATE = "./assets/images/screen/divergent_universe/enemy.png"
#: 同上（4K 归一化帧重切）：上游 enemy.png 走 compat 的**彩色**匹配只有 0.876（阈值 0.9）
#: ⇒ 4K 下"看不到敌人名牌"，全天只能靠盲点攻击开战。这个模板实测彩色 1.000。
ENEMY_TEMPLATE_ALT = "./assets/images/screen/divergent_universe/enemy_4k.png"
STAGE_TEMPLATE = "./assets/images/screen/divergent_universe/stage.png"
F_TEMPLATE = "./assets/images/share/base/F.png"
DOOR_TEMPLATE = "./assets/images/screen/divergent_universe/door.png"
#: 随意门前的 **F 交互提示**（★ 与 share/base/F.png 不是同一个东西、位置也完全不同）
DOOR_F_TEMPLATE = "./assets/images/screen/divergent_universe/f.png"
#: 2026-11-25 M1 回归抓到的真 bug 修复用：上游 ``f.png`` 在本机实测只有 0.888（阈值 0.9）
#: ⇒ ``_f_prompt()`` 永远不命中。这个是从 4K 归一化真帧（debug/prompthunt/h_00.png 的
#: (1087,600)-(1107,627)）重切的模板，线上实测 0.984 命中、负例 ≤0.367。两个模板取或判定。
DOOR_F_TEMPLATE_ALT = "./assets/images/screen/divergent_universe/f_4k.png"
#: 「造物调试台 · 选择拟造物品」这类**右侧面板**的 ✕ 关闭按钮（2026-11-25 18:44 实机抠图）
#: 实测区分度：面板帧 0.965~1.000 / 普通局内帧 0.252~0.363
EVENT_CLOSE_TEMPLATE = "./assets/images/screen/divergent_universe/event_close.png"
#: 裁剪格式与 DOOR_F_CROP 一致：(左, 上, 宽, 高) 的**比例**，不是框 —— 19:2x 踩过
EVENT_CLOSE_CROP = (1800 / 1920, 15 / 1080, 110 / 1920, 95 / 1080)
#: 「随意门」模板（粉色门 + 两只眼睛 + V 嘴 + 金色描边）：**远距离**就能认出，
#: 配合"门前 F 标签写「随意门」"做最终确认。2026-11-26 03:0x 从实机帧裁下（330x210）。
RANDOM_DOOR_TEMPLATE = "./assets/m7a/images/screen/divergent_universe/random_door.png"
#: 多尺度匹配的缩放范围（远→近）
RANDOM_DOOR_SCALES = (0.22, 0.28, 0.35, 0.44, 0.55, 0.68, 0.85, 1.05,
                      1.30, 1.60, 1.95, 2.40, 2.95)
#: 匹配阈值（实测同一帧自匹配 1.000；不同视角经验值 0.6 以上可用）
RANDOM_DOOR_SCORE = 0.62
#: 下面两个裁剪照抄 M7A ``process_random_door`` 的同名局部变量（2026-11-24 09:25 读源码发现）：
#: 我们此前用 F_CROP=(998,473,40,30) 去找这个 F 提示，位置完全不同 ⇒ **永远命中不了**，
#: 于是"看到门却进不去"。正确位置在画面中下方偏右（y≈595~632）。
DOOR_F_CROP = (1078 / 1920, 595 / 1080, 37 / 1920, 37 / 1080)
DOOR_ICON_CROP = (1146 / 1920, 585 / 1080, 57 / 1920, 57 / 1080)
ENEMY_CROP = (675 / 1920, 41 / 1080, 274 / 1920, 37 / 1080)     # 顶部敌人名牌
STAGE_CROP = (33 / 1920, 52 / 1080, 68 / 1920, 60 / 1080)       # 左上角阶段图标
F_CROP = (998 / 1920, 473 / 1080, 40 / 1920, 30 / 1080)         # 屏幕中央的 F 提示

#: 阶段行正则（完整解析才算数，残读一律当"没变化"）
# ★ 2026-11-29 19:1x（r89 实测）：位面那个字 OCR 会读成「工/丁/二」等杂字，
#   严格限定 [一二三] 会让整个阶段行解析失败 ⇒ 状态机判定"无阶段"、卡在等待。
#   位面本来就不参与进度判断（见 _progress_key），所以放成**任意单字**。
# ★ 2026-11-29 20:1x（r92 实测）：OCR 会把**左括号吞掉**（读到 '9/13)第一位面-首领'），
#   正则要求严格 "^\(" ⇒ 整行解析失败 ⇒ 状态机"等阶段行"，明明门就在前方却不动。
#   两侧括号都改成可选；进度/区域仍是必填。
_STAGE_RE = re.compile(r"^\(?(\d+)/(\d+)\)?第(.)位面(?:-(.+))?$")



def _stage_invalidate() -> None:
    """占位：**阶段行已不再缓存**（2026-12-02 作者要求建护栏）。

    历史：这里曾实现 0.8 秒时间缓存，结果是**所有"等待阶段行变化"的循环都被毒化**
    （21 处循环一直读到旧值；按 F 后等面板出现永远判失败）。现在同轮复用改为
    显式传参 `_stage_key(txt=...)`，因此本函数只保留为兼容占位，不做任何事。
    """
    return None

#: 合法区域名（照抄 M7A ``check_stage`` 的 keywords）。
#: ★ 2026-11-24 01:35 实机：OCR 会读到截断的「(1/13)第一位面-战」（少一个"斗"），
#: 这个串仍然能通过上面的正则（区域捕获是 `.+`）⇒ 被当成"阶段已推进"。
#: 所以必须再校验区域名是不是**已知关键词**，否则视为无效读。
STATION_KEYWORDS = ("战斗", "精英", "事件", "异常", "奖励", "财富", "冒险",
                    "商店", "铸造", "空白", "首领", "休整", "转化")


# ---------------------------------------------------------------- 就绪编排
def _leave_pause_if_any(why: str = "") -> bool:
    """发现自己停在**差分宇宙暂停面板**时： ESC 关掉它，回到局内继续跑。

    ★ 2026-11-30 作者要求：「如果要回到区域中继续跑就按 esc 退出，而不是卡在这等半天」。
      重置场景不归这里管（`_reset_position_closed` 会点「暂离」）。
    """
    if _screen_kind() != "pause":
        return False
    log.info("暂停面板 ⇒ 按 ESC 回到局内继续跑（%s）", why or "非重置场景")
    _hud_kind("pause", "ESC 回到局内")
    _send_key_raw("esc", up=False)
    time.sleep(0.05)
    _send_key_raw("esc", up=True)
    time.sleep(1.0)
    return _screen_kind() == "in_run"



def _confirm_du_if_needed(timeout: float = 10.0) -> bool:
    """入口链尾部收尾：如果停在「继续进度」的确认弹窗上，就点「确认」。

    ★ 2026-11-30 实测（r126）：入口模块点完「继续进度」后弹出
      「当前存档非本周演算进度…确定继续进度吗？/取消/确认」，入口模块不认识它
      ⇒ 判"入口失败 用时 137s"。而我们的状态机早就认识 du_confirm 了。
    这里复用 `_screen_kind()` + `_click_reset_button()`（不新写检测/点击）。
    """
    deadline = time.monotonic() + max(1.0, timeout)
    while time.monotonic() < deadline:
        _obs_invalidate()          # ★ 2026-12-21：轮询看新帧（同重置循环根因）
        kind = _screen_kind()
        if kind == "in_run":
            return True
        if kind == "du_confirm":
            if _click_reset_button("确认", (0.0, 0.0, 1.0, 1.0)):
                log.info("入口收尾：点了「确认」（继续进度弹窗）")
                _decide("entry", phase="du_confirm_clicked")
            time.sleep(1.2)
            continue
        time.sleep(0.8)
    log.warning("入口收尾：%.0fs 内没回到局内（最后界面=%s）", timeout, _screen_kind())
    return _screen_kind() == "in_run"


#: 这些状态算"已经在局内/可直接干活"（恢复链到此为止）
_IN_RUN_STATES = ("in_run", "du_home", "world_entrance", "guide")


def ensure_in_run(max_rounds: int = 3, timeout: float = 180.0) -> tuple[bool, str]:
    """**从任意界面回到局内**（作者 2026-12-01：完善恢复链）。

    为什么需要（实机两次踩到）：
        `_reset_position_closed()` 一趟只走**一段**路。实测：
          · kicked（顶号弹窗）⇒ 一趟只走到 login 就返回（5.8s），停在登录页；
          · 得再跑一趟才 login → … → in_run（29.6s）。
        作者要求"恢复链完善"⇒ 这里把它**包成往返循环**：一路跑到 in_run 或到轮次上限。

    行为（每一步都复用既有实现，不新增判据）：
        for 轮次 in 1..max_rounds:
            当前界面 ∈ _IN_RUN_STATES ⇒ 成功
            调 `_reset_position_closed(timeout)`（唯一的重置实现）
            记录每轮的 (起始状态 → 结束状态)

    :return: (ok, detail) —— detail 里带每轮轨迹，便于日志核对
    """
    trace = []
    for i in range(1, max_rounds + 1):
        try:
            k0 = _screen_kind()
        except Exception:                              # noqa: BLE001
            k0 = "unknown"
        if k0 in _IN_RUN_STATES:
            return True, "已在局内（%s），无需恢复；轨迹=%s" % (k0, trace or "[]")
        try:
            ok1, d1 = _reset_position_closed(timeout=timeout)
        except Exception as exc:                        # noqa: BLE001
            return False, "第 %d 轮重置异常 %s: %s；轨迹=%s" % (
                i, type(exc).__name__, exc, trace)
        try:
            k1 = _screen_kind()
        except Exception:                              # noqa: BLE001
            k1 = "unknown"
        trace.append(f"{k0}→{k1}")
        log.info("恢复链第 %d 轮：%s → %s（ok=%s detail=%s）", i, k0, k1, ok1, d1)
        if k1 in _IN_RUN_STATES:
            return True, "第 %d 轮到达 %s；轨迹=%s" % (i, k1, trace)
        # ★ 2026-12-15：被顶下线恢复的最后一步会落在**大世界** —— `_screen_kind()` 不认识它
        #   （="unknown"），但 OneDragon 的 `screen.current_screen()` == "main"。
        #   大世界不是"重置链"的辖区（要 ESC→指南→差分宇宙，那是 entry 的活）⇒ 立刻交回，
        #   别把剩下轮次 × timeout 白耗（实测 23:39：3 轮 × 120s ≈ 6 分钟）。
        try:
            from sr_od.app.div_uni.m7a_compat import screen as _scr_early

            if k0 in ("kicked", "login") and k1 == "unknown" and \
                    _scr_early.current_screen() == "main":
                return False, "第 %d 轮后已到大世界（main）⇒ 交给 entry 入口；轨迹=%s" % (i, trace)
        except Exception:                              # noqa: BLE001
            pass
    return False, "轮次用尽仍未到局内（%d 轮）；轨迹=%s" % (max_rounds, trace)


def ensure_ready(controller, *, enter_run: bool = True, retries: int = 2) -> bool:
    """把游戏送到"已进局且稳定"的状态（入口 + 重试 + 稳定性确认）。

    宁可多花 60 秒确认，也别在错的地方启动 loop —— loop 在错界面会静默空转，
    看起来像"卡死"，非常耗排查时间。
    """
    # ★ 2026-11-25 19:2x 实机：上一次运行崩在"点关闭按钮"那一刻，游戏被留在造物调试台面板里
    #   ⇒ ESC 退不出去 ⇒ ensure_ready 连试 3 次全失败（每次 ~2 分钟）。入口前先尝试关面板。
    try:
        _dismiss_event_panel(max_seconds=3.0)
    except Exception as exc:                    # noqa: BLE001
        log.debug('ensure_ready 忽略异常', exc)

    from sr_od.app.div_uni.m7a_compat import screen

    for _ in range(30):
        if controller.is_game_window_ready:
            break
        log.info("等待游戏窗口…")
        time.sleep(2)
    if not controller.is_game_window_ready:
        log.error("游戏窗口一直没就绪")
        return False

    if screen.is_in_run():
        log.info("已在局内，跳过入口")
        return True

    # ★ 2026-12-15（作者）：**被顶下线 / 登录页 ⇒ 先走恢复链** `ensure_in_run()`。
    #   实机 22:58：被顶号弹窗 ⇒ `_screen_kind()`='kicked'，但这里直接进了 entry 的
    #   `_normalize_to_world()`（它用 OneDragon 的 `screen.current_screen()`，对这个弹窗
    #   是 unknown）⇒ 连按 6 次 ESC 退不出去。
    #   而 `ensure_in_run()`（2026-12-01 写的"恢复链"）**一直没有生产调用方**（只有测试）。
    #   现在接上：只有 kicked/login 才走它（其它界面仍走原 entry 流程，行为不变）。
    try:
        _k_ready = _screen_kind()
    except Exception:                           # noqa: BLE001
        _k_ready = "unknown"
    if _k_ready in ("kicked", "login"):
        log.info("入口：当前=%s ⇒ 走恢复链 ensure_in_run()（被顶下线/登录页）", _k_ready)
        _ok_rec, _det_rec = ensure_in_run(max_rounds=3, timeout=120.0)
        log.info("恢复链：ok=%s detail=%s", _ok_rec, _det_rec)
        if _ok_rec:
            return True
        log.warning("恢复链没把界面拉回局内 ⇒ 继续走 entry 入口流程")

    # ★★ 2026-11-30（作者裁定 A）：**unknown 状态 fail-closed** ——
    #   认不出界面时**不许点击**（入口链里点「指南」@固定坐标曾经把界面点成每日实训）。
    #   只等一小会儿看状态会不会自己稳定下来；仍 unknown 就明确报"认不出界面"，不乱动。
    _leave_pause_if_any("入口前")          # ★ 暂停面板 ⇒ 先回局内，别干等
    _waited = 0.0
    while _screen_kind() == "unknown" and _waited < 15.0:
        _obs_invalidate()          # ★ 2026-12-21：轮询看新帧
        time.sleep(1.0)
        _waited += 1.0
    if _screen_kind() == "unknown":
        log.warning("入口：界面持续 unknown（%.0fs）⇒ fail-closed，不做任何点击", _waited)
        _decide("entry", result="blocked", why="unknown_screen")
        return False

    for attempt in range(1, retries + 2):
        log.info("入口尝试 %d/%d（enter_run=%r）", attempt, retries + 1, enter_run)
        # ★★ 2026-11-30 作者裁定：**不要看门狗线程** —— 一个状态机就够。
        #   入口导航放到后台线程里跑，主循环按状态机处理界面（du_confirm 就点确认），
        #   这样不存在"两个线程抢同一个界面"的问题。
        import threading

        _entry_err: list = []

        def _entry_worker():
            try:
                entry.navigate_to_mode_select(timeout=300, enter_run=enter_run)
            except Exception as exc:                  # noqa: BLE001
                _entry_err.append(f"{type(exc).__name__}: {exc}")

        _th = threading.Thread(target=_entry_worker, daemon=True)
        _th.start()
        _deadline = time.monotonic() + 330.0
        while _th.is_alive() and time.monotonic() < _deadline:
            _obs_invalidate()       # ★ 2026-12-21：轮询看新帧（入口链在另一线程点，快照会过期）
            _k = _screen_kind()
            if _k == "in_run" and enter_run:
                break
            if _k == "du_confirm":
                if _click_reset_button("确认", (0.0, 0.0, 1.0, 1.0),
                                       exact=False, max_len=4, exclude=("取消",)):
                    log.info("入口(状态机)：跨周确认框 ⇒ 点了「确认」")
                    _decide("entry", phase="du_confirm_state_machine")
                    time.sleep(1.0)
            time.sleep(0.6)
        if _entry_err:
            log.warning("入口异常：%s", _entry_err[-1])
        if enter_run:
            _confirm_du_if_needed(timeout=12.0)       # ★ 入口尾部：可能要确认「继续进度」

        if not enter_run:
            return True

        stable = 0
        for _ in range(50):
            if screen.is_in_run():
                stable += 1
                if stable >= 3:
                    log.info("已进局并连续确认 %d 次", stable)
                    return True
            else:
                stable = 0
            time.sleep(2.5)
        log.warning("第 %d 次入口后仍未稳定进局（当前 %r）", attempt, screen.current_screen())
    return False


# ---------------------------------------------------------------- re-enter
def _reenter_via_terminal(self, timeout: float = 120.0) -> bool:
    """**安全的重新进入**：F(差分宇宙) → 开始游戏 → 继续进度。

    ★ 2026-11-28 07:5x 实机事故：轻量返回失败后走 ``navigate_to_mode_select``
      （手机菜单 → 星际和平指南 → 差分宇宙），结果点进了旁边的**「梦境护照」**，
      把这一局彻底带丢。而实际有效路径极简：暂离后角色就站在差分宇宙终端前，
      **按 F** → 首页「开始游戏」 → 模式选择「继续进度」。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    def click_text(target: str, min_y: float = 0.0) -> bool:
        pos = _find_text_pos(target, min_y=min_y)
        if pos is None:
            return False
        auto.click_element_with_pos(((pos[0] - 4, pos[1] - 4), (pos[0] + 4, pos[1] + 4)))
        log.info("  点了「%s」@%r", target, pos)
        return True

    started = time.monotonic()
    for i in range(4):
        if time.monotonic() - started > timeout:
            break
        if _stage_text():
            log.info("已回到局内（阶段=%r）", _stage_text())
            return True
        lab = _prompt_label() or ""
        if "差分宇宙" in lab:
            log.info("  差分宇宙终端前（F 标签=%r）⇒ 按 F", lab)
            _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True); time.sleep(0.2)
            time.sleep(3.5)
            continue
        if click_text("开始游戏"):
            time.sleep(3.5)
            continue
        if click_text("继续进度"):
            time.sleep(6.0)
            continue
        if click_text("继续进度", min_y=0.55):
            time.sleep(6.0)
            continue
        log.info("  终端安全路径第 %d 次没找到可操作项 ⇒ ESC 清面板", i + 1)
        _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True); time.sleep(0.3)
        time.sleep(1.2)
    return bool(_stage_text())


def _our_re_enter(self, timeout: float = 120.0) -> bool:
    """替换移植代码的 ``process_re_enter``：用我们**已验证**的入口来续档。

    M7A 版是 暂离 → 等主世界 → 按 F 进大厅 → ``change_to(mode_select)`` → 自己点继续进度。
    它假设"F 一定站在终端旁"，我们从区域里暂离时不在终端旁 ⇒ F 那步被跳过
    ⇒ change_to 把界面带进局内 ⇒ 它再点「继续进度」就点空 ⇒ RuntimeError。
    """
    from sr_od.app.div_uni.m7a_compat import auto, screen

    log.info("重新进入关卡（使用我们的入口实现）")
    started = time.monotonic()

    # ★ 2026-11-25 19:0x 实机：停在「造物调试台」事件面板里时，ESC 关不掉它 ⇒
    #   resume_to_mode_select 的整条路径全失败（连试 3 次都退不出来，12 分钟全废）。
    #   所以重进前**先把能认出来的面板点掉**，再按一次 ESC 兜底。
    for i in range(3):
        try:
            _p = _event_close_pos()
        except Exception:                    # noqa: BLE001
            _p = None
        if _p is None:
            break
        log.info("重进前：先点掉事件面板的关闭按钮 @%r（第 %d 次）", _p, i + 1)
        auto.click_element_with_pos(_p)
        time.sleep(1.0)
    if not screen.is_in_run():
        log.info("重进前：不在局内（界面=%r）⇒ 按 ESC 关掉可能的面板", screen.current_screen())
        _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True)
        time.sleep(1.5)

    ok = entry.resume_to_mode_select(timeout=timeout)
    if not ok:
        # ★ 2026-11-28 07:5x：原来这里走 navigate_to_mode_select（手机菜单导航），
        #   实测会点进旁边的「梦境护照」把对局带丢。改成**终端安全路径**。
        log.info("轻量返回失败 ⇒ 走终端安全路径（F 差分宇宙 → 开始游戏 → 继续进度）")
        ok = _reenter_via_terminal(self, timeout=min(180.0, timeout))
    if not ok:
        # 点模式卡有时会**直接续档进局**（界面 divergent_in_run），此时也算达成目的
        if screen.is_in_run():
            log.info("已在局内 ⇒ 视为重进成功")
            return True
        log.error("两种方式都没能回到续档屏")
        return False

    # ★ 2026-12-14（FMEA M7）：重置链里 **「继续进度」已经点了、人已经进局**，
    #   这里再找一次「继续进度」必然 20s 超时 ⇒ 误报「重置失败」
    #   （实机 11:38:43 点了 @(587,754) → 11:39:10 报没找到）。
    #   所以先看「是不是已经进局 / 有没有 du_confirm 确认框」，再决定要不要点。
    _k7 = _screen_kind()
    if _k7 == "in_run" or _stage_text():
        log.info("重置：已在局内（阶段=%r）⇒ 不用再点继续进度", _stage_text())
        return True
    if _k7 == "du_confirm":
        _confirm_du_if_needed(timeout=8.0)
        log.info("重置：遇到「继续进度」确认框 ⇒ 点了确认")
        return bool(_stage_text()) or _screen_kind() == "in_run"
    if not entry._click_text("continue", timeout=min(20.0, timeout)):
        log.error("没找到「继续进度」按钮")
        return False

    if not self.wait_stage_after_continue():
        raise RuntimeError("重新进入关卡失败")
    log.info("重新进入关卡完成，用时 %.0fs", time.monotonic() - started)
    # ★ 2026-11-28 08:2x 实机 bug：原来返回 ``has_stage_changed()``，而"重置位置"重进的
    #   是**同一阶段**（3/13 奖励区），阶段没变 ⇒ 被判成失败，调用方直接放弃策略。
    #   正确判据是"阶段行存在"（= 已经在局内），不是"变了"。
    if not _stage_text():
        log.warning("重进后仍未读到阶段行")
        return False
    return True


# ---------------------------------------------------------------- 感知/动作
def _screen_sig():
    """取一张极小的灰度缩略图当"画面指纹"，用于判断有没有走动。"""
    from sr_od.app.div_uni.m7a_compat import auto
    try:
        auto.take_screenshot()
        img = auto.screenshot
        if img is None:
            return None
        return list(img.convert("L").resize((40, 22)).getdata())
    except Exception:                      # noqa: BLE001
        return None


def _sig_diff(a, b) -> float:
    """两个指纹的平均像素差（0~255）。"""
    if not a or not b or len(a) != len(b):
        return 999.0
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))



#: 事件页「右侧正文面板」ROI（只算这块的指纹，避开角色待机动画/背景光效）
EVENT_TEXT_PANEL = (0.72, 0.03, 0.27, 0.58)


def _panel_sig(crop_ratio=EVENT_TEXT_PANEL):
    """取**指定区域**的灰度缩略指纹（判断这一块有没有变）。

    ★ 2026-12-13：`_screen_sig()` 是**全屏** 40x22 指纹 + 阈值 0.05（在 mean-abs
      灰度尺度上等于「完全没变」）⇒ 角色待机呼吸/背景光效都会让 `_changed` 恒 True
      ⇒「画面连续没变」永远数不到 ⇒ 事件页一直点 ▼（实测 18:49 连点 3 次没反应）。
      改成只看右栏正文面板，阈值 2.0（实测抖动 <1，翻页/换文案 >8）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        img = auto.screenshot
        if img is None:
            return None
        w, h = img.size
        x, y, rw, rh = crop_ratio
        box = (int(x * w), int(y * h), int((x + rw) * w), int((y + rh) * h))
        return list(img.crop(box).convert("L").resize((32, 16)).getdata())
    except Exception:                      # noqa: BLE001
        return None
#: 名牌 OCR 两级 ROI（2026-11-29 13:1x 用 5 张真帧标定，正负各半）：
#:   一级 顶部12% x 中间64% 缩 0.5  → 实测 ~150ms（427ms→150ms 的关键）
#:   二级 顶部25% 全宽（兜底）      → ~830ms，仅一级没命中时跑
ENEMY_ROI_FAST = (0.18, 0.0, 0.64, 0.12)
ENEMY_ROI_WIDE = (0.0, 0.0, 1.0, 0.25)
ENEMY_OCR_SCALE = 0.5
#: 名牌判据：只要「等级N / Lv.N」，**不匹配怪物名字**
ENEMY_PAT = None


def _enemy_ocr_once(crop, scale: float) -> bool:
    """在指定 ROI 上跑一次 OCR，看有没有「等级N」。"""
    import cv2
    import re

    from sr_od.app.div_uni.m7a_compat import auto

    global ENEMY_PAT
    if ENEMY_PAT is None:
        ENEMY_PAT = re.compile(r"等级\s*\d+|Lv\.?\s*\d+")
    try:
        frame = _frame_grab()
        if frame is None:
            return False
        h, w = frame.shape[:2]
        x1, y1, cw, ch = crop
        sub = frame[int(y1 * h):int((y1 + ch) * h), int(x1 * w):int((x1 + cw) * w)]
        if sub.size == 0:
            return False
        if scale != 1.0:
            sub = cv2.resize(sub, (max(64, int(sub.shape[1] * scale)),
                                   max(32, int(sub.shape[0] * scale))),
                             interpolation=cv2.INTER_AREA)
        auto._set_screenshot_for_test(cv2.cvtColor(sub, cv2.COLOR_BGR2RGB))
        auto.perform_ocr()
        for _b, (txt, _sc) in (auto.ocr_result or []):
            if ENEMY_PAT.search(txt or ""):
                return True
        return False
    except Exception as exc:                 # noqa: BLE001
        log.debug("_enemy_ocr_once 失败: %s", exc)
        return False
    finally:
        try:
            auto.clear_injected_screenshot()
        except Exception:                    # noqa: BLE001
            pass


#: 名牌底板模板（从 r68 真帧顶部切的深色圆角条一角，44x50）
#: 标定（2026-11-29 13:2x，3 正 2 负真帧，灰度单尺度匹配，**~5ms**）：
#:   positive 0.941 / 1.000 / 0.947   negative 0.340 / 0.382
#: ⇒ 阈值 0.80 分离度充足。这是**实时判据**（每 0.1~0.2 秒都能跑）。
ENEMY_TPL_BAR = "du_4k/nameplate_bar.png"
ENEMY_TPL_Z = "du_4k/nameplate_z.png"
ENEMY_ROI_TPL = (0.0, 0.0, 1.0, 0.14)
ENEMY_TPL_THRESHOLD = 0.80


#: 模板缓存（首次读盘后常驻，避免每帧 IO）
_ENEMY_TPL_CACHE: dict = {}


def _see_enemy_fast() -> bool:
    """**模板法**判名牌（实测 **≈5ms**）：实时循环用这个，不要每轮跑 OCR。

    ★ 2026-11-29 13:2x 从 r68 真帧切模板并标定（3 正 2 负，灰度单尺度 TM_CCOEFF_NORMED）：
        BAR 模板 正 0.941~1.000 / 负 0.340~0.382  ⇒ 阈值 0.80（分离度充足）
        Z   模板 正 0.900~1.000 / 负 0.547~0.578
      比 17x25 的旧 `enemy_4k.png`（正 0.998 / 负 0.6~0.7，无区分度）可靠得多。
    注意：这里**直接调用 OpenCV**（不走 `auto.find_element`）——实测那条路在本帧上不命中。
    """
    import cv2

    frame = _frame_grab()
    # ★ 2026-11-29 17:0x 方案 B 的配套：全链路帧统一 4K 后，敌人名牌模板（按 1920 标定的）
    #   直接匹配会失效且慢 2 倍（实测 44ms > 25ms 上限、3 张正帧全漏）。
    #   ⇒ 敌人快检**内部降到 1920** 再匹配（resize ~2ms），门检测仍用 4K。
    if frame is not None and getattr(frame, "shape", (0, 0))[1] > 1920:
        import cv2 as _cv2

        frame = _cv2.resize(frame, (1920, 1080), interpolation=_cv2.INTER_AREA)
    if frame is None:
        return False
    h, w = frame.shape[:2]
    x1, y1, cw, ch = ENEMY_ROI_TPL
    sub = frame[int(y1 * h):int((y1 + ch) * h), int(x1 * w):int((x1 + cw) * w)]
    if sub.size == 0:
        return False
    gray = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    for name in (ENEMY_TPL_BAR, ENEMY_TPL_Z):
        tpl = _ENEMY_TPL_CACHE.get(name)
        if tpl is None:
            try:
                from pathlib import Path

                p = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / name
                t = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
                if t is None:
                    continue
                tpl = t
                _ENEMY_TPL_CACHE[name] = t
            except Exception as exc:         # noqa: BLE001
                log.debug("读模板 %s 失败: %s", name, exc)
                continue
        if tpl.shape[0] >= gray.shape[0] or tpl.shape[1] >= gray.shape[1]:
            continue
        res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        score = float(res.max())
        if score >= ENEMY_TPL_THRESHOLD:
            log.debug("名牌模板命中 %s score=%.3f", name, score)
            return True
    return False


def _see_enemy_ocr() -> bool:
    """OCR 判「名牌在不在」：**两级 ROI**，先快后准。

    ★ 2026-11-29 13:0x~13:1x 实测（5 张真帧：3 正 2 负）：
      ① 只用 17x25 的 `enemy_4k.png` 模板**没有区分度**（真怪帧 0.998 / 其余 0.6~0.7）。
      ② `get_single_line_text(crop=顶部)` **只返回一行**（实测 '(9/13）'）⇒ 名牌永远读不到。
      ③ 必须 `perform_ocr()` 拿全部结果再扫。
      ④ ROI/缩放标定（同 5 帧，全 5/5 正确）：
           顶部25%全宽 827ms → 顶部12%x中间80% 408ms → …10%x70%缩0.35 273ms
           → 9%x60%缩0.4 194ms → **8%x50%缩0.5 118ms**
         取保守档 **12% x 64% 缩 0.5（≈150ms）** 做一级，25% 全宽做兜底。
    """
    if _enemy_ocr_once(ENEMY_ROI_FAST, ENEMY_OCR_SCALE):
        return True
    return _enemy_ocr_once(ENEMY_ROI_WIDE, 1.0)


def _see_enemy(fast_only: bool = False) -> bool:
    """顶部敌人名牌是否出现（= 敌人处在前方视野内）。

    ★ 2026-11-25 09:0x 由 M1 回归集抓到：上游 ``enemy.png`` 经 compat 的**彩色**匹配
      在 4K 归一化帧上只有 **0.876**（阈值 0.9）⇒ 名牌明明在也判"看不到"，
      于是 11-24 全天都只能靠盲点攻击碰运气进战斗。同一帧用 4K 重切模板
      （enemy_4k.png）彩色匹配 **1.000**。与 F 提示一样：两个模板取或，避免
      假设"新模板在 1080p 也一定适用"。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    for tpl in (ENEMY_TEMPLATE, ENEMY_TEMPLATE_ALT):
        if tpl and auto.find_element(tpl, "image", 0.9, crop=ENEMY_CROP) is not None:
            return True
    # ★ 2026-11-29 13:0x：删掉 `if fast_only: return False`。
    #   它让开怪循环在**真怪在眼前**时判 False（r68 帧 000012 铁证：名牌清晰、脚本说无怪）。
    #   模板没有区分度（见 _see_enemy_ocr 注释），所以**必须**走 OCR。
    # ★ 2026-11-29 13:2x：**先跑 5ms 的模板**（真帧标定：正 0.94~1.00 / 负 0.34~0.38），
    #   命中就直接 True；只有没命中才付 OCR 的钱（两级 ROI ≈180ms 起）。
    try:
        if _see_enemy_fast():
            return True
    except Exception as exc:                 # noqa: BLE001
        log.debug("_see_enemy_fast 异常: %s", exc)
    return _see_enemy_ocr()


def _see_enemy_fast_or_ocr() -> bool:
    """快模板（5ms）没命中时**再用 OCR 复核**（2026-12-20 作者裁定 B）。

    背景：快模板 `nameplate_bar/z` 漏 **boss/精英名牌** —— 30 帧 `enemy_plate` 集实测
    TP 12 / FN 3（`等级87凶梦传染` / `等级88黑日狮鹫` / `等级95示死祸源：`）/ FP 0；
    `_see_enemy()`（模板+OCR）30/30。用于「见怪就停」这类漏了会从 boss 旁边走过去的调用点。
    """
    try:
        if _see_enemy_fast():
            return True
    except Exception as exc:                 # noqa: BLE001
        log.debug("_see_enemy_fast 异常: %s", exc)
    try:
        return bool(_see_enemy_ocr())
    except Exception as exc:                 # noqa: BLE001
        log.debug("_see_enemy_ocr 异常: %s", exc)
        return False

#: 闭环动作的默认重试次数与"验一次"的间隔
VERIFY_TRIES = 2
VERIFY_INTERVAL = 0.45


def _verified_action(name: str, do, verify, tries: int = VERIFY_TRIES,
                     interval: float = VERIFY_INTERVAL) -> dict:
    """**闭环执行**：做一次 → 验一次 → 没生效再试（最多 tries 次）。

    ★ 2026-11-28 15:5x 作者要求：操作必须闭环（例：按 F 要验证它真的触发了）。
      这是所有"发出去就算完"的动作的统一外壳。返回 ``{"ok","tries","reason"}``，
      并写一条 ``decision[verified]`` 供回放统计。

    约定：
      * ``do(i)``   第 i 次（0 基）动作；
      * ``verify()`` 返回 ``(ok, reason)``；
      * 每次动作后验 3 遍（每遍间隔 interval），任一通过即算成功。
    """
    tries = max(1, int(tries))
    last = ""
    for i in range(tries):
        try:
            do(i)
        except Exception as exc:             # noqa: BLE001
            last = f"do异常:{type(exc).__name__}"
            log.warning("[闭环] %s 执行异常：%s", name, last)
        for _ in range(3):
            time.sleep(interval)
            try:
                ok, reason = verify()
            except Exception as exc:         # noqa: BLE001
                ok, reason = False, f"verify异常:{type(exc).__name__}"
            last = reason
            if ok:
                _decide("verified", name=name, ok=True, tries=i + 1, reason=str(reason)[:40])
                return {"ok": True, "tries": i + 1, "reason": reason}
        time.sleep(0.15)
    _decide("verified", name=name, ok=False, tries=tries, reason=str(last)[:40])
    log.warning("[闭环] %s 未生效（%d 次）：%s", name, tries, last)
    return {"ok": False, "tries": tries, "reason": last}


# ===================== 4K 原生存取（作者 2026-11-28 20:3x：以后全部按 4K）=====================
#: 实测的"原生 / 归一化"比例（由窗口宽 ÷ OneDragon standard_width 得出，不写死）
NATIVE_SCALE = 0.0
#: 最近一次原生截图的尺寸
NATIVE_SIZE = (0, 0)


def _find_game_hwnd():
    """找**真正的游戏窗口**。

    ★ 2026-11-28 20:4x 实测：`FindWindow(None, "崩坏：星穹铁道")` 返回的是句柄 83233350，
      但它的 `GetClientRect` = (0,0,0,0)（僵尸窗口）；真实窗口是 46597140，客户区 3840×2160。
      ⇒ 必须枚举所有同标题窗口，取**客户区面积最大**的那个。
    """
    try:
        import ctypes

        import win32gui

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        best = (0, 0)
        found = []

        def _cb(h, _):
            if not win32gui.IsWindowVisible(h):
                return True
            if "星穹铁道" not in win32gui.GetWindowText(h):
                return True
            l, t, r, b = win32gui.GetClientRect(h)
            area = max(0, r - l) * max(0, b - t)
            if area > 0:
                found.append((area, h))
            return True

        win32gui.EnumWindows(_cb, None)
        if found:
            best = max(found)
        return best[1]
    except Exception:                        # noqa: BLE001
        return 0


def _native_scale() -> float:
    """返回 **原生像素 / 1920 归一化像素** 的比例（4K 窗口 ⇒ 2.0）。

    ★ 为什么需要它：OneDragon 的 `PcControllerBase` 把画面归一化到 1920×1080 再交给我们，
      于是"远处门上的眼睛只有 4~5 px"⇒ 检不到（归一化把细节压掉一半）。
      作者决定**以后一律用 4K 原生坐标**；所有 1080p 标定的像素常量都要 × 该比例。
    """
    global NATIVE_SCALE
    if NATIVE_SCALE > 0:
        return NATIVE_SCALE
    try:
        import win32gui

        h = _find_game_hwnd()
        if h:
            left, top, right, bottom = win32gui.GetClientRect(h)
            w = right - left
            NATIVE_SCALE = (w / 1920.0) if w > 0 else 1.0
            return NATIVE_SCALE
    except Exception as exc:                        # noqa: BLE001
        log.debug('_native_scale 忽略异常', exc)
    # 2026-11-29 12:3x 审查发现4：**失败不缓存**。原来把 1.0 永久写进 NATIVE_SCALE，
    #   之后所有原生点击静默按 1080 坐标落点（4K 下全部点偏一半）。
    return 1.0


#: ★ 2026-12-01（作者裁定 A）：**唯一参考空间 = 4K 原生**。
#   · 本机游戏窗口固定 3840×2160，模板/素材也是 4K 原生的 ⇒ 主流程零重采样
#   · 小分辨率输入**上采样到参考空间**（放大不增信息，但保证坐标语义唯一）
#   · 所有"几何 → err → 转向"只能吃参考空间坐标，进来前先过 `_ref_assert_cx`
#   · 便宜的大范围搜索可以用 1/2 粗搜，但**输出的框必须换算回参考空间**
REF_W = 3840
REF_H = 2160
REF_CX = REF_W // 2                  #: 参考空间画面中心 x（= 1920）
REF_DEAD_RATIO = 0.015               #: 居中死区 = 1.5% 参考宽度（= 57px，约 13px@1920）

#: 关键几何常量一律写成**比例**（乘 REF_W/REF_H 得像素），杜绝"像素魔数"
EV_X_RATIO = (0.104, 0.896)          #: 事件框中心允许范围（原 1920 空间 200~1720）
TITLE_X_RATIO = (0.15, 0.85)         #: 标题牌 x 允许范围（原 1920 空间 288~1632）
TITLE_Y_MAX_RATIO = 0.55             #: 标题牌 y 上限
DOOR_MIN_W_RATIO = 0.026             #: 门最小宽度（原 1080p 标定 50px / 1920）


def _ref_size() -> tuple[int, int]:
    """参考空间尺寸（4K）。"""
    return REF_W, REF_H


def _to_ref(bgr):
    """把任意分辨率的帧**换算到参考空间 4K**（同尺寸则原样返回，零拷贝）。"""
    import cv2

    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    if (w, h) == (REF_W, REF_H):
        return bgr
    return cv2.resize(bgr, (REF_W, REF_H), interpolation=cv2.INTER_LINEAR)


def _ref_assert_cx(cx: float, tag: str = "几何") -> float:
    """**断言坐标在参考空间内**（今天踩过：4K 的 cx 当 1920 用，err 虚高一倍）。"""
    if not (0 <= float(cx) <= REF_W):
        raise AssertionError(f"{tag} 坐标不在参考空间 4K 内：cx={cx}（应 0~{REF_W}）")
    return float(cx)


def _ref_px_ratio(ratio: float) -> int:
    """比例 → 参考空间像素。"""
    return int(round(ratio * REF_W))


def _px(frame, v1080: float, default: float = 1.0) -> int:
    """把 **1080p 标定的像素值**换算到**这一帧自己的尺度**。

    ★ 2026-11-28 20:5x：不能用窗口大小算比例 —— 同一次运行里，喂进来的帧可能是
      1080 归一化（OneDragon）也可能是 4K 原生（我们自己抓）。**谁喂帧就按谁的宽度算**，
      这样两条通路都不会错。
    """
    try:
        w = frame.shape[1]
    except Exception:                        # noqa: BLE001
        w = 0
    scale = (w / 1920.0) if w else default
    return int(round(v1080 * scale))


def S(px: float) -> int:
    """把 **1080p 标定的像素值** 换算到**原生像素**（4K 下 ×2）。"""
    return int(round(px * _native_scale()))


def _capture_native():
    """抓**原生分辨率**的一帧（BGR）。4K 窗口 ⇒ 3840×2160，不做归一化。

    失败时返回 ``None``，调用方应退回 `_frame_grab()`（归一化路径）。
    """
    global NATIVE_SIZE
    try:
        import ctypes

        import cv2
        import numpy as np
        import win32gui
        from mss import mss

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        h = _find_game_hwnd()
        if not h:
            return None
        l, t, r, b = win32gui.GetClientRect(h)
        w, hh = r - l, b - t
        if w <= 0 or hh <= 0:
            return None
        # 客户区在屏幕上的原点（含标题栏偏移）
        ox, oy = win32gui.ClientToScreen(h, (0, 0))
        with mss() as sct:
            grab = np.asarray(sct.grab({"left": ox, "top": oy, "width": w, "height": hh}))
        bgr = cv2.cvtColor(grab, cv2.COLOR_BGRA2BGR)
        NATIVE_SIZE = (bgr.shape[1], bgr.shape[0])
        return bgr
    except Exception:                        # noqa: BLE001
        return None


#: 位移估计（相位相关）采样参数：缩到 1/4 再算，只取画面中段避开 HUD
SHIFT_SCALE = 0.25
SHIFT_BAND = (0.04, 0.96, 0.18, 0.84)     # x1, x2, y1, y2（比例）
#: 判定"确实移动了"的双门槛
SHIFT_MIN_PX = 1.2
#: _walk_checked 的"走动前一帧"（相位相关基准）
_walk_prev_bgr = None
SHIFT_MIN_RESP = 0.15
#: ★ 2026-12-13：**强位移阈值** —— 夜城这类重复纹理会把相位相关置信度打到 0.02~0.04，
#:   但画面实际平移 169~369px（真机实测）。只靠 resp 会把"真的走了"判成"被挡"。
#:   静置对照实测 dx=0.22px ⇒ 8px 有 36 倍余量。
SHIFT_MIN_PX_STRONG = 8.0
#: **否决**门槛：置信度低于此值时，不许把"走了"改判成"被挡"
SHIFT_VETO_RESP = 0.45

#: 本进程是否已做过一次颜色交叉校验（每进程一次就够）
_COLOR_CHECKED = False


# ---------------------------------------------------------------- 观测快照（P1，2026-12-15）
# 作者：「这些抓帧如果是同一张图的话其实可以合并，减少冗余」。
#   实测一个战斗单步 38~46s，动作只有 3s 走位 + 一下平A；其余全是识别，而且
#   同一帧被全屏 OCR 了 3~4 遍（_screen_kind 4.5s / _in_battle_now 6.0s /
#   _door_lock_state 3.5s / _see_enemy 3.0s …）。
# 规矩：
#   · `_obs_begin()` 在 `flow_step_once()` 开头调（一步 = 一次决策）→ 本步内
#     `_frame_grab()` **只抓一次**、`_ocr_frame_norm()` 对同一帧 **只算一次**；
#   · **任何输入动作**都调 `_obs_invalidate()`：动作后画面变了，必须重抓重 OCR
#     （闭环验证不许拿旧帧）。
#   · 一步结束 `_obs_end()`；不在步内时行为与改前完全一致（不缓存）。
_OBS: dict = {"active": False, "bgr": None, "rows": None}


def _obs_begin() -> None:
    """进入一条单步：清空快照（下一次 `_frame_grab()` 重新抓）。

    ★ 2026-12-21（性能）：**已在一条单步里**（`_our_loop` 步前观测先开快照，再调 `flow_step_once`）
      ⇒ 沿用同一帧（不再清空）：步前读 + flow 单步共用一次抓帧 + 一次 OCR。
    """
    if _OBS["active"]:
        return
    _OBS["active"] = True
    _OBS["bgr"] = None
    _OBS["rows"] = None
    try:                     # P1：把「发过输入 ⇒ 快照作废」挂到 auto 的动作钩子上
        # 用 **automation 模块** 拿 `_ACTION_HOOKS`（模块级）；不要 import auto as X ——
        # auto 的别名会被「属性面检查」当成 Automation 实例，`X._ACTION_HOOKS` 会被判不存在。
        from sr_od.app.div_uni.m7a_compat import automation as _obs_automation
        if _obs_invalidate not in _obs_automation._ACTION_HOOKS:
            _obs_automation._ACTION_HOOKS.append(_obs_invalidate)
    except Exception:        # noqa: BLE001
        pass
    # ★ 2026-12-28（作者：「能录一万帧呢，空间够用」）：每次输入动作也存一帧进持续存证
    _ensure_action_evidence_hook()


def _obs_end() -> None:
    """离开单步：不再缓存。"""
    _OBS["active"] = False
    _OBS["bgr"] = None
    _OBS["rows"] = None


def _obs_invalidate() -> None:
    """发过输入 ⇒ 画面变了：丢掉帧与 OCR 缓存，下一次 `_frame_grab()` 重新抓。"""
    _STAGE_FRAME_CACHE[0] = None; _STAGE_FRAME_CACHE[1] = ""   # 2026-12-16：阶段行帧缓存也作废
    try:
        from sr_od.app.div_uni.m7a_port import frame_source as _FS_inv

        _FS_inv.invalidate()       # ★ 2026-12-29（优化 5）：抓帧短缓存也要作废（点完看到的一定是新帧）
    except Exception:              # noqa: BLE001
        pass
    if _OBS["active"]:
        _OBS["bgr"] = None
        _OBS["rows"] = None


def _action_evidence_hook() -> None:
    """**每一次输入动作发完** → 抓一帧进持续存证（evidence kind="action" action="input"）+ 喂 frame_watch。

    ★ 2026-12-28（作者：「能录一万帧呢，空间是够用的，不用担心」）：以前只有 `flow_step_once`
      每步开头一帧 —— 一步内的 走位 / 战斗 / 事件 / 面板关闭 / 暂离 / 确认 都没帧。
      `automation._ACTION_HOOKS` 是 m7a 输入原语（automation / frame_ops / asud）的公共出口；
      runner 的 `_send_click_norm` / `_send_key_raw` 也补了 `_notify_action()`。
      只写盘 + 日志，不改任何判定/动作；抓帧失败/非帧对象（单测 fake）就跳过。
    """
    try:
        from sr_od.app.div_uni.m7a_port import evidence as _ev
        from sr_od.app.div_uni.m7a_port import frame_watch as _fw

        _f = _frame_grab_uncached()
        if _f is None or not hasattr(_f, "shape"):
            return
        _extra = {"flowSeq": _FLOW_SEQ}
        try:                       # ★ 2026-12-29（作者 A）：click_phys 的点击明细（x/y/前台/SendInput 返回值）
            from sr_od.app.div_uni.m7a_compat import frame_ops as _fo_detail

            _d = getattr(_fo_detail, "_LAST_ACTION_DETAIL", None)
            if isinstance(_d, dict) and _d:
                _extra.update(_d)
                _d.clear()
        except Exception:          # noqa: BLE001
            pass
        try:
            # ★ 2026-12-31（作者：统一日志）：每个输入动作也写一行进 .log/div_uni.log
            log.info("动作[input] flow#%d %s", _FLOW_SEQ, _extra)
        except Exception:              # noqa: BLE001
            pass
        _ev.record(_f, kind="action", action="input", extra=_extra)
        try:
            _fw.observe(_f, flow_seq=_FLOW_SEQ, tag="action:input")
        except Exception:                      # noqa: BLE001
            pass
    except Exception as exc:                   # noqa: BLE001
        log.debug("动作存证(input)失败：%s", exc)


def _ensure_action_evidence_hook() -> None:
    """确保动作级存证钩子挂在 `automation._ACTION_HOOKS` 上（幂等）。

    `_obs_begin()` 每步都会调；`div_uni_app._worker` 在 app 一启动也调一次 ⇒
    **进局前的入口链/读分/暂离** 的动作也有帧。
    """
    try:
        from sr_od.app.div_uni.m7a_compat import automation as _act_auto

        if _action_evidence_hook not in _act_auto._ACTION_HOOKS:
            _act_auto._ACTION_HOOKS.append(_action_evidence_hook)
    except Exception:                          # noqa: BLE001
        pass


def _notify_input_action() -> None:
    """通知 `automation._ACTION_HOOKS`（观测快照作废 + 动作级持续存证）—— 给 runner 的输入原语用。"""
    try:
        from sr_od.app.div_uni.m7a_compat import automation as _act_auto

        _act_auto._notify_action()
    except Exception:                          # noqa: BLE001
        pass


def _frame_grab():
    """P1：一步内一帧。有快照就用快照，没有就抓（`_frame_grab_uncached`）。"""
    if _OBS["active"] and _OBS["bgr"] is not None:
        return _OBS["bgr"]
    _f = _frame_grab_uncached()
    if _OBS["active"] and _f is not None:
        _OBS["bgr"] = _f
        _OBS["rows"] = None
    return _f


def _frame_grab_uncached():
    """抓一帧 **BGR**，尺寸 == 窗口物理尺寸（**契约校验，不静默放大**）。

    ★ 2026-11-29 作者要求"要有机制保证截图尺寸/颜色不再出错"，因此这里改成：
       ① 用 DwmGetWindowAttribute 取**物理**矩形（不受 DPI 虚拟化影响）；
       ② mss 抓该矩形（BGRA → BGR）；
       ③ 结果过 `frame_contract.assert_frame`：尺寸不符**直接报错**；
       ④ 每个进程第一次调用时做一次**双通道颜色交叉校验**（mss vs PIL），
          平均差 > 8 就告警（通道弄反时会 >40）。
    任何一步失败都返回 None 并记日志，绝不 resize 糊过去。
    """
    from sr_od.app.div_uni.m7a_port import frame_contract as FC

    try:
        # ★ 2026-11-29 18:0x：**测试注入优先**。回归测试用 auto._set_screenshot_for_test()
        #   注入 fixture 帧；如果这里直接走真实窗口抓帧，测试就会测到游戏实时画面
        #   （实测后果：敌人回归 3 张正帧全 FAIL、_see_enemy_fast 被 4K→1920 缩放拖到 97ms）。
        from sr_od.app.div_uni.m7a_compat import auto as _auto0

        if getattr(_auto0, "_injected_frame", None) is not None:
            _auto0.take_screenshot()
            _img0 = _auto0.screenshot
            if _img0 is not None:
                import numpy as _np0

                _a0 = _np0.asarray(_img0)
                return _a0[:, :, :3] if (_a0.ndim == 3 and _a0.shape[2] == 4) else _a0

        hwnd = _game_hwnd()
        if not hwnd:
            # ★ 离线/测试模式（无游戏窗口，例如用 fixture 帧跑回归）：
            #   回退到 compat 帧源，但**不做任何缩放/通道转换**（auto.screenshot 已是 BGR）。
            #   这条分支只用于没有真实窗口的场景，线上永远走上面的契约路径。
            from sr_od.app.div_uni.m7a_compat import auto as _auto

            _auto.take_screenshot()
            img = _auto.screenshot
            if img is None:
                log.warning("抓帧失败：既无游戏窗口，也没有可用的帧源")
                return None
            import numpy as _np

            arr = _np.asarray(img)
            if arr.ndim == 3 and arr.shape[2] == 4:
                arr = arr[:, :, :3]
            return arr
        # ★ G3（2026-12-16）：原生抓帧走**唯一实现** frame_source.grab4k（契约校验+颜色校验都搬过去了）
        from sr_od.app.div_uni.m7a_port import frame_source as _FS

        frame = _FS.grab4k(hwnd)
        if frame is None:
            log.warning("抓帧失败：原生抓帧返回 None")
            return None
        # ★ 2026-11-30（作者要求）：HUD 画在画面底部中间（远程也能看到），
        #   但**识别用的这份帧**必须把它抹掉，否则 OCR/模板/门检测都被污染。
        try:
            from sr_od.app.div_uni.m7a_port import hud as _hud

            frame = _hud.mask_rect(frame)
        except Exception:  # noqa: BLE001
            pass
        return frame
    except Exception as exc:                 # noqa: BLE001
        log.warning("抓帧异常：%s: %s", type(exc).__name__, exc)
        return None



def _frame_shift(bgr_a, bgr_b):
    """用**相位相关**估计两帧平移量（光学鼠标原理）。返回 (dx, dy, response)。

    ★ 2026-11-28 16:0x 作者建议：侧移这种"看不出有没有动"的动作，用鼠标光学检测那套闭环。
      实现要点：
        · phaseCorrelate 求整体刚体平移 —— 正好匹配"角色走动/侧移导致场景平移"；
        · 汉宁窗抑制边界硬切；
        · 只取中段（避开顶部 HUD 与最下方地面强反光）；
        · 先缩到 1/4 再算，速度够、精度回到原尺度（结果除以 SHIFT_SCALE）。
    """
    import cv2
    import numpy as np

    if bgr_a is None or bgr_b is None or bgr_a.shape != bgr_b.shape:
        return 0.0, 0.0, 0.0
    h, w = bgr_a.shape[:2]
    x1, x2 = int(SHIFT_BAND[0] * w), int(SHIFT_BAND[1] * w)
    y1, y2 = int(SHIFT_BAND[2] * h), int(SHIFT_BAND[3] * h)
    ga = cv2.cvtColor(bgr_a[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(bgr_b[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    size = (max(64, int(ga.shape[1] * SHIFT_SCALE)), max(64, int(ga.shape[0] * SHIFT_SCALE)))
    ga = cv2.resize(ga, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    gb = cv2.resize(gb, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    win = cv2.createHanningWindow((ga.shape[1], ga.shape[0]), cv2.CV_32F)
    try:
        (sx, sy), resp = cv2.phaseCorrelate(ga, gb, win)
    except Exception:                        # noqa: BLE001
        return 0.0, 0.0, 0.0
    return sx / SHIFT_SCALE, sy / SHIFT_SCALE, float(resp)


def _moved(bgr_a, bgr_b) -> bool:
    """两帧之间是否**确实发生了移动**（位移与置信度双门槛）。"""
    dx, dy, resp = _frame_shift(bgr_a, bgr_b)
    return (dx * dx + dy * dy) ** 0.5 >= SHIFT_MIN_PX and resp >= SHIFT_MIN_RESP


def _strafe_checked(direction: str = "d", seconds: float = 0.8, grab=None) -> bool:
    """**侧移闭环**：侧移一段 → 相位相关验证画面是否真的平移了。

    返回 True = 确实移动；False = 没动（被挡/卡住）。
    """
    grab = grab or _frame_grab
    before = grab()
    if before is None:
        _strafe_step(seconds, direction)      # 抓不到帧就退回开环，至少动作要做
        return True
    _strafe_step(seconds, direction)
    time.sleep(0.12)
    after = grab()
    dx, dy, resp = _frame_shift(before, after)
    _mag = (dx * dx + dy * dy) ** 0.5
    # ★ 2026-12-13（作者裁决 A）：**位移大就算动**，resp 只作辅助。
    #   实测 2026-12-13 21:45：纯 D 0.6s 位移 168.9px，但 resp=0.04 ⇒ 旧判据报"被挡"。
    moved = _mag >= SHIFT_MIN_PX_STRONG or (_mag >= SHIFT_MIN_PX and resp >= SHIFT_MIN_RESP)
    _decide("strafe", direction=direction, seconds=seconds, moved=moved,
            dx=round(dx, 1), dy=round(dy, 1), resp=round(resp, 2))
    if not moved:
        log.info("侧移 %s %.1fs 后画面几乎没平移（dx=%.1f dy=%.1f resp=%.2f）⇒ 判被挡",
                 direction, seconds, dx, dy, resp)
    return moved


def _walk_checked(seconds: float, sprint: bool = True, min_diff: float = 0.6) -> bool:
    """走一段并**验证真的移动了**（闭环）。被挡住返回 False，调用方可换策略。

    ★ 之前 ``_walk`` 是开环的：按住 W 睡 N 秒就当走成了。顶栏/花坛把角色卡住时
      上层完全不知道，只会一遍遍"再走一次"。

    ★ 2026-12-14：`global` 必须写在 docstring 之后（否则 docstring 不再是函数文档）；
      并修正 `log.debug(字符串, 变量)` 缺占位符的用法。
    """
    global _walk_prev_bgr
    _walk_prev_bgr = _frame_grab()          # 走动前留一帧（相位相关基准）
    from sr_od.app.div_uni.m7a_compat import auto

    before = _screen_sig()
    auto.press_key_down("w")
    if sprint:
        auto.press_key_down("shift")
    try:
        time.sleep(max(0.3, seconds))
    finally:
        auto.press_key_up("w")
        if sprint:
            auto.press_key_up("shift")
    sig = _screen_sig()
    d = _sig_diff(before, sig) if (before and sig) else -1.0
    # ★ 2026-11-28 16:0x：叠一层相位相关判断，防止"整屏灰度差被骗"（实测 diff=19 却原地不动）。
    # ★ 2026-11-28 17:4x 实机惨案：一开始把相位相关当**否决**用 —— 近距离第三人称视角下
    #   它的置信度常年只有 0.0~0.2，于是每步都判"没动"（日志 diff 恒等于 0.40），
    #   100 秒一步未走、反复抖动。正确用法：**高置信才否决**，否则只当正向加分。
    _dx = _dy = _resp = 0.0
    try:
        _fb = _frame_grab()
        if _walk_prev_bgr is not None and _fb is not None:
            _dx, _dy, _resp = _frame_shift(_walk_prev_bgr, _fb)
            _shift = (_dx * _dx + _dy * _dy) ** 0.5
            # ★ 2026-12-14：与 `_strafe_checked` **同口径** —— 位移大就算动了。
            #   夜城这类重复纹理会把 resp 打到 0.02~0.04，而实际平移 169px；
            #   旧写法要求 resp≥0.15 才给正向加分 ⇒ 真走了也被判「被挡」。
            if (_shift >= SHIFT_MIN_PX_STRONG
                    or (_shift >= SHIFT_MIN_PX and _resp >= SHIFT_MIN_RESP)):
                d = max(d, 1.0)              # 正向加分：确实平移了
            elif _resp >= SHIFT_VETO_RESP:
                d = min(d, 0.4)              # 高置信否决：确实没动
    except Exception as exc:                        # noqa: BLE001
        log.debug("_walk_checked 忽略异常：%s", exc)
    ok = d >= min_diff
    _decide("walk", seconds=round(seconds, 2), moved=ok, diff=round(d, 2),
            dx=round(_dx, 1), dy=round(_dy, 1), resp=round(_resp, 2))
    if not ok:
        log.info("走了 %.1f 秒画面几乎没变（差 %.2f）⇒ 判定被挡", seconds, d)
    return ok


def _click_verified(name: str, pos, verify, tries: int = VERIFY_TRIES) -> bool:
    """点一个区域并**验证界面有响应**（闭环）。

    用法举例（事件选项页的「确定」）::

        _click_verified("event_confirm", ((x-4, y-4), (x+4, y+4)),
                        lambda: (txt_after != txt_before, "正文变化"))
    """
    from sr_od.app.div_uni.m7a_compat import auto

    return _verified_action(name, lambda _i: auto.click_element_with_pos(pos),
                            verify, tries=tries)["ok"]


def _walk(seconds: float, sprint: bool = True, stop_on_enemy: bool = True) -> bool:
    """按住 W 前进；看到敌人名牌就提前返回 True。按键一定在 finally 释放。"""
    from sr_od.app.div_uni.m7a_compat import auto

    auto.press_key_down("w")
    if sprint:
        auto.press_key_down("shift")
    found = False
    deadline = time.monotonic() + max(0.5, seconds)
    try:
        while time.monotonic() < deadline:
            if stop_on_enemy and _see_enemy():
                found = True
                break
    finally:
        auto.press_key_up("w")
        if sprint:
            auto.press_key_up("shift")
    return found


def _strafe(key: str, seconds: float) -> None:
    from sr_od.app.div_uni.m7a_compat import auto

    auto.press_key_down(key)
    time.sleep(seconds)
    auto.press_key_up(key)
    time.sleep(0.3)


#: 指路箭头（▸▸▸）的青色区间（2026-11-27 18:0x 从实机帧裁切确认）
GUIDE_ARROW_LO = (78, 100, 130)
GUIDE_ARROW_HI = (102, 255, 255)
#: 判定阈值：总像素面积 ≥ 800 且至少 2 个箭头块（滤掉零散青色高光）
GUIDE_ARROW_MIN_AREA = 800
GUIDE_ARROW_MIN_COUNT = 3


# ===================== M7A 的"过区"原样移植（2026-11-27 22:4x） =====================
#: 上半屏：M7A 在 ``[0, 1920, 0, 540]`` 里 OCR 区域标签（参考 diver.py::find_portal）
PORTAL_TOP_CROP = (0.0, 0.0, 1.0, 0.5)
#: 屏幕中心 x 与允许偏差（M7A: bias=(box[0]+box[1])//2-950，|bias|<=50）
PORTAL_CENTER_X = 950
PORTAL_TOL = 50

#: 居中死区：按 1920 归一化宽度的像素数（@1920=30px，@4K=60px）。
#: ★ 2026-12-10（作者选 A）：旧值是 154px@4K（= 2% 屏宽×2），实测门偏 110~130px 时
#:   每轮都判「已居中」⇒ 一次都不转视角，直走 0.5 秒⇒门越来越偏最后出画。
CENTER_TOL_PX_1080 = 30.0

#: A7：本进程首次居中时是否现场实测转向增益（旧路径 measure_turn_gain 的做法）
USE_GAIN_PROBE = os.environ.get("USE_GAIN_PROBE", "1") not in ("0", "false", "False")
#: 区域类型偏好（M7A 默认值 + 首领/休整最高）
# ★ 2026-12-01（作者定稿顺序）**唯一来源** = `station_policy.STATION_PRIORITY`
#   空白 > 商店 > 战斗 > 精英 > 奇遇 > 铸造 > 财富 > 奖励 > 事件 > 遭遇
#   旧表（{奖励:3,事件:3,…}）已废弃 —— 三张表互相矛盾是今天反复踩坑的根源之一。
from sr_od.app.div_uni.m7a_port import station_policy as _SP   # noqa: E402

PORTAL_PREFER = dict(_SP.PORTAL_PREFER)
PORTAL_PREFER.update({"首领": 99, "休整": 99, "位面": 0, "异常": 0})


def _ocr_text_boxes(crop) -> list:
    """OCR 一块区域，返回 ``[{text, box, cx}]``（box 用 4 点角，cx 取左右中点）。"""
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        auto.perform_ocr()
    except Exception:                        # noqa: BLE001
        return []
    out = []
    for box, (text, _conf) in (auto.ocr_result or []):
        try:
            tl, br = auto.calculate_text_position(box, False)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_ocr_text_boxes 跳过异常项', exc)
            continue
        cx = (tl[0] + br[0]) // 2
        cy = (tl[1] + br[1]) // 2
        h = 0
        try:
            h, w = auto.screenshot.size[1], auto.screenshot.size[0]
        except Exception:                    # noqa: BLE001
            h, w = 1080, 1920
        if not (crop[0] * w <= cx <= (crop[0] + crop[2]) * w
                and crop[1] * h <= cy <= (crop[1] + crop[3]) * h):
            continue
        out.append({"text": (text or "").strip(), "box": (tl, br), "cx": cx, "cy": cy})
    return out


def _portal_type_of(text: str) -> str | None:
    """从 OCR 文本判断区域类型（M7A 用 get_text_type + 偏好表）。"""
    for k in PORTAL_PREFER:
        if k in (text or ""):
            return k
    return None


def _find_portal(desired: str | None = None):
    """**M7A::find_portal 等价物**：上半屏找「XX（区域）」标签，按偏好打分选最优。

    返回 ``{"score","type","box","bias"}``；找不到返回 None。
    """
    best = None
    for it in _ocr_text_boxes(PORTAL_TOP_CROP):
        t = it["text"]
        if ("区" not in t and "域" not in t):
            continue
        ptype = _portal_type_of(t)
        if ptype is None:
            continue
        score = PORTAL_PREFER.get(ptype, 0) + (10 if ptype == desired else 0)
        bias = it["cx"] - PORTAL_CENTER_X
        cand = {"score": score, "type": ptype, "box": it["box"], "bias": bias,
                "text": t}
        if best is None or cand["score"] > best["score"]:
            best = cand
    return best


def _aim_portal(portal, max_steps: int = 10):
    """**M7A::aim_portal 等价物**：转视角直到标签中心距屏幕中心 ≤ 50px。"""
    for _ in range(max_steps):
        if portal is None:
            return None
        bias = portal["bias"]
        if abs(bias) <= PORTAL_TOL:
            return portal
        # 每 100px 偏差 ≈ 12°（我们的标定 40px/度 ⇒ 100px 位移 ≈ 2.5°… 这里按实测收敛）
        deg = max(-60.0, min(60.0, bias / 12.0))
        _turn_ctx("door_in_view_center", "fine", deg / 120.0)
        time.sleep(0.35)
        nxt = _find_portal(portal.get("type"))
        if nxt is None:
            # 转丢了 ⇒ 回正一点再找
            _turn_ctx("door_in_view_center", "fine", -deg / 240.0)
            time.sleep(0.3)
            return portal
        portal = nxt
    return portal


def _forward_until(self, want_texts=(), timeout: float = 8.0) -> bool:
    """**M7A::forward_until 等价物**：按住 W 边走边轮询 F 提示。

    命中 ``want_texts``（或任何可交互提示）⇒ 按 F，再 S 轻退 + F 确认进入。
    返回 True 表示"确实触发了一次交互"。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()
    started = time.monotonic()
    auto.press_key_down("w")
    try:
        while time.monotonic() - started < timeout:
            time.sleep(0.25)
            k = _stage_key()
            if k is None or (key0 is not None and k != key0):
                log.info("走到区域入口 ⇒ 阶段变化（%r → %r）", key0, _stage_text())
                return True
            if _f_prompt_stable(2, 0.1):
                lab = _prompt_label()
                hit = (not want_texts) or any(w in (lab or "") for w in want_texts)
                if hit or _is_random_door_label(lab):
                    auto.press_key_up("w")
                    log.info("走到入口，F 提示=%r ⇒ 按 F", lab)
                    if _press_f_series(key0):
                        return True
                    auto.press_key_down("w")
                else:
                    # 不是我们要的（台座/事件）⇒ 不按，侧移绕开
                    auto.press_key_up("w")
                    _strafe_step(0.9, "d")
                    auto.press_key_down("w")
    finally:
        auto.press_key_up("w")
    return False


def _pass_portal(self, desired: str | None = None, tries: int = 2) -> bool:
    """**M7A::portal_opening_days 等价物**：找区域 → 对准 → 走过去 → 进门。

    失败重试时做"战术退出"（M7A 的做法），我们复用 ``_our_re_enter``（= 重置位置）。
    """
    for i in range(tries):
        portal = _find_portal(desired)
        if portal is None:
            log.info("上半屏没看到区域标签（第 %d/%d 次）", i + 1, tries)
            _turn_step("after_battle_find_door", "search")                      # 9°/步（唯一参数源）
            time.sleep(0.3)
            continue
        log.info("看到区域入口：%r 类型=%s 偏差=%d", portal["text"], portal["type"], portal["bias"])
        portal = _aim_portal(portal)
        if portal is not None:
            _decide("portal", type=portal["type"], bias=portal["bias"])
        if _forward_until(self, want_texts=(portal["type"],) if portal else (), timeout=10.0):
            return True
    return False


def _find_guide_arrow():
    """找**指路箭头**（青色 ▸▸▸），返回 ``((x1,y1),(x2,y2))`` 或 None。

    ★ 2026-11-27 18:0x：差分宇宙区域里有游戏自带的**方向标记**（青色像素风三角箭头，
      通常 2~4 个并排）。它是免费的导航线索 —— 朝它走就是朝游戏推荐的方向走，
      比"随机巡逻 90 秒"高效得多。颜色比门稳定（门有光照/透视变化，箭头是 UI 风格）。

    实测（debug/arrows/020005_to_door_detected.png）：最大组正好套住一组 4 个箭头。
    """
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        shot = auto.screenshot
        if shot is None:
            return None
        frame = np.asarray(shot)
        bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    except Exception:                        # noqa: BLE001
        return None

    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(GUIDE_ARROW_LO), np.array(GUIDE_ARROW_HI))
    band = np.zeros_like(mask)
    band[int(0.12 * h):int(0.80 * h), :] = 255      # 只看画面中部，避开 HUD
    mask = cv2.bitwise_and(mask, band)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        area = bw * bh
        if area < 120 or area > 8000:
            continue
        ar = bw / max(1, bh)
        if not (0.45 <= ar <= 2.6):
            continue
        if float(cv2.contourArea(c)) / max(1, area) < 0.35:
            continue
        blobs.append((x, y, bw, bh))
    if not blobs:
        return None
    blobs.sort(key=lambda b: (b[1], b[0]))
    groups: list[list[tuple]] = []
    for b in blobs:
        placed = False
        for g in groups:
            lx, ly, lw, lh = g[-1]
            if abs(ly - b[1]) <= max(24, lh) and abs(b[0] - lx) <= max(120, 3 * lw):
                g.append(b)
                placed = True
                break
        if not placed:
            groups.append([b])
    best = None
    for g in groups:
        x1 = min(b[0] for b in g)
        y1 = min(b[1] for b in g)
        x2 = max(b[0] + b[2] for b in g)
        y2 = max(b[1] + b[3] for b in g)
        area = (x2 - x1) * (y2 - y1)
        w_g, h_g = x2 - x1, y2 - y1
        wide = (w_g / max(1, h_g)) >= 1.5          # 真箭头又宽又扁；地面高光接近方形
        if area >= GUIDE_ARROW_MIN_AREA and len(g) >= 3 and wide:
            if best is None or area > best[0]:
                best = (area, ((x1, y1), (x2, y2)))
    return best[1] if best else None


def _follow_guide_arrow(self, max_seconds: float = 20.0) -> bool:
    """朝指路箭头走一段（先对准再前进，边走边重新检测）。

    返回 True 表示"这轮确实跟着箭头走了"（调用方据此决定是否继续巡逻）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()
    started = time.monotonic()
    seen = 0
    while time.monotonic() - started < max_seconds:
        box = _find_guide_arrow()
        if box is None:
            break
        seen += 1
        (x1, y1), (x2, y2) = box
        _turn_to_door(box, max_steps=2)      # 复用"对准框中心"的转向
        _walk(0.9, sprint=True, stop_on_enemy=True)
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("跟着指路箭头走 ⇒ 阶段推进：%r → %r", key0, _stage_text())
            return True
    if seen:
        _decide("guide_arrow", seen=seen, seconds=time.monotonic() - started)
        log.info("跟箭头走了 %d 次（%.0fs）", seen, time.monotonic() - started)
        return seen > 0
    return False


#: 相对拖拽标定：**400px ≈ 10°**（2026-11-26 02:0x 实测：dx=+400 让事件框 cx 443→241）
#: 眼睛模板 NCC 阈值（单眼 / 配对平均分）。2026-11-29 15:4x 由 0.65 降到 0.55：
#:   实测斜视角下门的一只眼 0.69、另一只只有 ~0.60 ⇒ 旧阈值配不出对，整扇门被漏检。
#:   降阈值后仍保留全部几何约束（门宽/间距/水平）+ 门框粉色占比确认，防误报。
#: 眼睛模板缩放比例表。
#  ★ 2026-11-29 17:5x 实测（门前正面、门在画面里非常清楚）：`_find_door_by_eyes` 仍返回 None，
#    原因就是**尺度上限只到 1.0（108px 眼睛）**，而 4K 下走近时眼睛直径可达 **240px**。
#    实测：side=240 时匹配分 **0.706**（远超阈值），而我们从未试过这个尺度。
#    ⇒ 尺度表扩到 2.60（≈280px），按几何级数取，避免过多匹配（每次 ~35ms）。
#: 眼睛模板的缩放表（相对模板边长 108px）。
#  ★ 2026-11-29 17:5x 第三次修正（这次有硬数据）：
#    在 4K 全画幅正确帧上按边长扫描，**只有 side=56 命中 0.962**，而
#    side=48 → 0.463、side=64 → 0.573 —— 台阶太粗，正好跨过真实尺寸。
#    ⇒ 改成**几何级数**（公比 ≈1.12，0.22~2.70，共 21 档），
#      任意真实尺寸与最近档位的比值都 ≤6%，不会再"整档漏掉"。
#: 眼睛模板缩放档位（倍数于 108px 模板）。★ 2026-11-29 19:0x：
#  贴门时眼睛直径实测 **340px**（108×3.15），旧上限 21 档只到 2.12 倍(229px)
#  ⇒ 近距离整扇漏检。现在 27 档、公比 1.12、上限 4.10 倍(≈443px)。
EYE_SCALES = tuple(round(0.22 * (1.12 ** i), 3) for i in range(27))
#: 整门模板的缩放档位（模板本身各不相同，故用较粗的等比档位即可）
_DOOR_TPL_SCALES = tuple(round(0.75 * (1.10 ** i), 3) for i in range(18))

EYE_NCC_MIN = 0.50
#: 门框内粉色像素占比下限（门体是粉紫 H≈113，不是洋红）
DOOR_PINK_LO = (98, 40, 70)
DOOR_PINK_HI = (140, 255, 255)
DOOR_PINK_MIN_RATIO = 0.12

_REL_PX_PER_DEG = 40.0

def _game_hwnd():
    """取**真正的**游戏窗口句柄（按客户区面积最大挑）。

    ★ G3（2026-12-16）：**唯一实现搬到 `frame_source.game_hwnd()`** —— 抓帧类逻辑只许一份。
    """
    from sr_od.app.div_uni.m7a_port import frame_source as _FS

    return _FS.game_hwnd()


def _ensure_foreground() -> bool:
    """确保游戏在前台 —— **发送任何输入前必须过这一关**。

    ★ 2026-11-29 16:3x 根因：作者开了别的页面盖住游戏后，r76 那一整轮"转一圈找门"
      转了 **23 次**（日志里 turn_camera 决策 8+15 条）却一次都没转出画面变化 ——
      因为 **游戏不在前台，SendInput 的鼠标移动全发给了别的窗口**。
      截图不需要前台（所以画面照常能抓、能识别），但输入必须前台。
    """
    import ctypes

    u = ctypes.windll.user32
    hwnd = _game_hwnd()
    if not hwnd:
        return False
    if u.GetForegroundWindow() == hwnd:
        return True
    u.ShowWindow(hwnd, 9)          # SW_RESTORE
    u.keybd_event(0x12, 0, 0, 0)   # 合成 ALT，绕过前台锁
    u.SetForegroundWindow(hwnd)
    u.keybd_event(0x12, 0, 2, 0)
    for _ in range(10):
        if u.GetForegroundWindow() == hwnd:
            log.info("已把游戏窗口切回前台")
            return True
        u.SetForegroundWindow(hwnd)
        time.sleep(0.05)
    log.warning("前台切换失败：游戏窗口不是前台，输入可能无效")
    return False


def _rel_move(dx_px: int, dy_px: int = 0, steps: int = 30) -> None:
    """**只移动鼠标**（不按任何键）转视角 —— 星铁默认鼠标移动即转镜头。

    ★ 2026-11-29 15:1x 作者纠正：「转视角不是移动鼠标就行了吗，你点鼠标左键做什么，
      你知不知道左键是攻击」。
      实测确认旧的 `_rel_drag`（**按住左键** → 移动 → 松开）有两个问题：
        ① 没必要：星铁不按键、单纯移动鼠标就能转镜头；
        ② 危险：按下+松开若被判定为 click，会触发**一次普通攻击**（截图里出现过挥剑动作）。
      ⇒ 新增本函数：SendInput 只发 MOUSEEVENTF_MOVE，绝不发 DOWN/UP。
    """
    import ctypes
    from ctypes import wintypes

    # ★ 2026-12-17（run28 2/13 商店「门居中两轮 err 一模一样」的根因）：
    #   **相对鼠标移动 = 转视角 = 输入动作**，必须像其他入口那样作废 P1 快照（_obs_invalidate）。
    #   原来这里直接 SendInput、不通知 ⇒ `_rotate_feature_to_center` 的下一轮 `_frame_grab()`
    #   仍返回同一帧 ⇒ 门框/err 不变 ⇒ 判「转向无效」⇒ 居中超时 ⇒ 走重置。
    _obs_invalidate()
    try:                                     # L9：发输入前必须确认前台
        _ensure_foreground()
    except Exception:                        # noqa: BLE001
        pass

    user32 = ctypes.windll.user32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    MOVE = 0x0001

    def send(dx_: int, dy_: int) -> None:
        inp = INPUT(type=0, mi=MOUSEINPUT(dx_, dy_, 0, MOVE, 0, None))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    if dx_px == 0 and dy_px == 0:
        return
    per_x = int(dx_px / steps)
    per_y = int(dy_px / steps)
    for _ in range(steps):
        send(per_x, per_y)
        time.sleep(0.012)
    send(int(dx_px - per_x * steps), int(dy_px - per_y * steps))
    time.sleep(0.05)
    _notify_input_action()     # ★ 2026-12-28：转视角也是输入动作 → 动作级存证/钩子


def _rel_drag(dx_px: int, dy_px: int = 0, steps: int = 30) -> None:
    """**SendInput 相对位移**拖拽（按住左键 → 分步相对移动 → 松开）。

    ★ 2026-11-26 02:0x 定案（一步一探针实测）：
      ``auto.drag_mouse()``（绝对坐标跳变）返回 True 但**画面完全不动** ——
      ``_turn_camera`` 一直"看起来在转"、实际从未转动，这是此前所有
      "顶着墙/花坛、走不到出口"的**根本原因**。
      换成相对位移后立刻见效（dx=+400 ⇒ 事件框 cx 443 → 241）。
    """
    # ★ 2026-12-17（run28 2/13 商店「门居中两轮 err 一模一样」的根因）：
    #   **相对鼠标移动 = 转视角 = 输入动作**，必须像其他入口那样作废 P1 快照（_obs_invalidate）。
    #   原来这里直接 SendInput、不通知 ⇒ `_rotate_feature_to_center` 的下一轮 `_frame_grab()`
    #   仍返回同一帧 ⇒ 门框/err 不变 ⇒ 判「转向无效」⇒ 居中超时 ⇒ 走重置。
    _obs_invalidate()
    try:                                 # L9：发输入前必须确认前台
        _ensure_foreground()
    except Exception:                    # noqa: BLE001
        pass
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    MOVE, DOWN, UP = 0x0001, 0x0002, 0x0004

    def send(dx_: int, dy_: int, flags: int) -> None:
        inp = INPUT(type=0, mi=MOUSEINPUT(dx_, dy_, 0, flags, 0, None))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    if dx_px == 0 and dy_px == 0:
        return
    send(0, 0, DOWN)
    try:
        per_x = int(dx_px / steps)
        per_y = int(dy_px / steps)
        for _ in range(steps):
            send(per_x, per_y, MOVE)
            time.sleep(0.012)
        # 余数补齐，保证总量准确（否则小角度会累积误差）
        send(int(dx_px - per_x * steps), int(dy_px - per_y * steps), MOVE)
        time.sleep(0.05)
    finally:
        send(0, 0, UP)
    _notify_input_action()     # ★ 2026-12-28：拖拽转视角也是输入动作 → 动作级存证/钩子


def _turn_camera(dx_ratio: float = 0.14, duration: float = 0.35) -> None:
    """转镜头：``dx_ratio`` 为"角度比例"，**1.0 ≈ 120°**（+右 / −左）。

    ★ 2026-11-26 02:0x：实现换成 ``_rel_drag``（相对位移）。
      保留原比例语义（旧注释里 0.24≈35°、0.62≈90°、1.45≈180° 与 120°/单位 基本吻合），
      这样所有既有调用点的意图不变，但**现在真的会转**。
      ``duration`` 仅为兼容旧签名保留，不再使用（相对位移的节奏由 steps 控制）。
    """
    deg = float(dx_ratio) * 120.0
    # 2026-11-29 16:3x：输入前必须确保游戏在前台（否则鼠标移动发给了别的窗口，白转）
    _ensure_foreground()
    # 2026-11-29 15:1x 作者纠正：转视角只移动鼠标，**不许按左键**（左键=攻击）
    _rel_move(int(deg * _REL_PX_PER_DEG))

def _scan_enemy_by_turning(max_steps: int = 0, dx_ratio: float = 0.14) -> bool:
    """**不转身**，只看前方有没有敌人名牌。

    ★ 2026-11-29 08:2x 作者：「重置位置不就行了，门必然在前面方向」——
      不要靠转身找目标；r48/r49 实测转 200° 后一路顶边界（红色感叹号是边界）。
    """
    if max_steps <= 0:
        return _see_enemy()

    """小范围找敌人名牌（**左右各 40°**，不是转一圈）。

    ★ 2026-11-28 23:4x（作者口径 + M7A 一致）：
      「怪物一般就是 2 个或 3 个排列在前方，只要打中其中一个就会触发连续战斗」。
      M7A 的 `_battle_engage_by_z` 就是**一路向前**（keyDown w+shift → 见 Z → 再贴 1.5s → 平A两下），
      **从不转身找怪**。
      我们原来转 18 步（≈360°）会在房间里乱转身，反而把"怪在前方"这个前提破坏掉
      （r48 实测：转身 10 步≈200° 才看到名牌，然后一路被挡）。
      ⇒ 只允许 ±2 步（≈±40°）微调，转不到就说明怪不在附近，交给上层"向前走"。
    """
    if _see_enemy_fast_or_ocr():
        return True
    for i in range(max_steps):
        _turn_ctx("battle_search_enemy", "search", dx_ratio if i % 2 == 0 else -dx_ratio * 2)
        if _see_enemy_fast_or_ocr():
            log.info("小范围转身 %d 步后看到敌人名牌", i + 1)
            return True
    return False


def _approach_and_attack(self, max_steps: int = 10) -> bool:
    """朝已对准的方向**边走边打**；进入战斗返回 True。

    为什么边走边打：原来"先走 6 秒再连点 6 下"容易走过头（敌人已在身后），
    人打的时候就是一路点一路走。点击画面中心 = 朝该方向攻击并突进。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    for step in range(1, max_steps + 1):
        (_check_attack_enabled() and _send_click_norm(0.5, 0.5))
        time.sleep(0.35)
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
            log.info("阶段图标消失 ⇒ 已进入战斗（第 %d 步）", step)
            return True
        # ★ 2026-12-22：同上 —— 阶段图标有时在战斗里仍可见（宽容度 0.9）⇒ 再用战斗 HUD 复核。
        if _in_battle_now():
            log.info("战斗 HUD 已出现 ⇒ 已进入战斗（第 %d 步）", step)
            return True
        _walk(1.5, sprint=False, stop_on_enemy=False)
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
            log.info("阶段图标消失 ⇒ 已进入战斗（第 %d 步前压后）", step)
            return True
    return False


def _wait_battle_end(self, max_seconds: float = 420.0) -> bool:
    """等这场战斗结束。返回 True = **真的打完了**；False = 还有怪没打/超时。

    ★★ 2026-11-28 22:4x 修（r45 实测：首领区 0 秒就报"战斗结束"⇒ 假成功）：
      旧判据只有『阶段图标重新出现』—— 这个图标在**非战斗时也常常可见**（容忍度 0.9 且
      只在窄条里匹配），于是刚进战斗就判"结束"。

      新判据=**M7A 的两层叠加**（`simul.py:234` 注释「self.battle：最后一次处于战斗状态
      的时间，0 表示处于非战斗状态」）：
        ① **至少打过 MIN_BATTLE_SECONDS**：防止"刚开怪就判完"；
        ② 阶段图标出现 **且** 画面里没有敌人名牌（`_see_enemy()` 为假）；
        ③ 若阶段图标已出现**但仍有敌人名牌** ⇒ 作者规则「所有怪必打」：朝名牌方向边走边打，
           继续等，不返回 True。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    MIN_BATTLE_SECONDS = 8.0        # 一场战斗不可能 8 秒内结束（实测最短也在 15s 以上）
    started = time.monotonic()
    while time.monotonic() - started < max_seconds:
        if self.end_loop or self.stage_finish:
            return True
        elapsed = time.monotonic() - started
        stage_back = auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is not None
        if stage_back and elapsed >= MIN_BATTLE_SECONDS:
            # 阶段图标回来了，但先确认"还有没有怪"（作者规则：所有怪必打）
            try:
                still_enemy = bool(_see_enemy())
            except Exception:                # noqa: BLE001
                still_enemy = False
            if not still_enemy:
                log.info("战斗结束（阶段图标已恢复、无敌人名牌，用时 %.0fs）", elapsed)
                return True
            log.info("阶段图标已恢复但仍看到敌人名牌（%.0fs）⇒ 继续打，不打完不走", elapsed)
            try:
                _walk(1.5, sprint=False, stop_on_enemy=False)
            except Exception as exc:                # noqa: BLE001
                log.debug('_wait_battle_end 忽略异常', exc)
            time.sleep(0.5)
            continue
        if self.check_click_close() or self.check_title() or self.check_auto_battle():
            time.sleep(1.5)
            continue
        time.sleep(2.0)
    log.warning("等待战斗结束超时 %.0fs（可能还有怪没打完）", max_seconds)
    return False


# ---------------------------------------------------------------- 阶段文本
def _norm_stage_text(txt: str) -> str:
    """阶段行文本归一化（全角括号→半角、去装饰前缀、压空白、补掉字的位面字符）。"""
    txt = (txt or "").replace("（", "(").replace("）", ")")
    # ★ 2026-12-10 22:3x 实机：OCR 把位面与区域名之间的「-」读成 `=`
    #   ⇒ 正则要求 `-` ⇒ 整帧判「无阶段行」⇒ 循环误以为阶段行消失、24 轮空转。
    #   这里把所有见过的分隔符变体统一归一成半角 `-`（归一化层收口，正则保持严格）。
    for _sep in ("－", "—", "=", "＝", "~", "～", "〜", "﹦", "–", "―"):
        txt = txt.replace(_sep, "-")
    txt = re.sub(r"^[^0-9(]*", "", txt)
    txt = re.sub(r"\s+", "", txt)
    # ★ 2026-12-02：OCR 会把「第一位面」读成「位面」（掉字）⇒ 补成 `?` 让 _STAGE_RE 仍能匹配
    txt = txt.replace("第位面", "第?位面")
    return txt if ("/" in txt or "位面" in txt) else ""


def _stage_text() -> str:
    """读左上角阶段行并归一化（全角括号→半角、去掉装饰前缀、压缩空白）。

    ★ 2026-12-02（作者裁定 A）：**单行 OCR 失败时用全屏 OCR 拼**。
      实测 2/13 第一位面-异常 那一帧：`get_single_line_text(IN_RUN_LINE_CROP)` 返回空，
      而全屏 OCR 顶部拿到两段碎片 `（2/13）第` + `位面-异常`（"一"掉了）。
      单行读不到就拼碎片 —— 阶段行是**所有后续判断的基础**，读空等于主循环瞎了。
    """
    from sr_od.app.div_uni.m7a_compat import auto, screen

    # ★ 2026-12-10（根因修复）：**先读整行所有文字再拼**。
    #   `get_single_line_text` 只返回 OCR 的第一段；阶段行被切成两段
    #   ('(6/13）' + '位面-战斗') 时只拿到后半段 ⇒ 解析必然 None
    #   （战斗区判不出、过区判定失效，2026-12-10 实录）。
    txt = _norm_stage_text(auto.get_all_text(crop=screen.IN_RUN_LINE_CROP) or "")
    if not (txt and _parse_stage(txt) is not None):
        txt = _norm_stage_text(auto.get_single_line_text(crop=screen.IN_RUN_LINE_CROP,
                                                          max_retries=1) or "")
    if txt and _parse_stage(txt) is not None:
        return txt

    # 兜底：全屏 OCR 顶部条带（阶段行在最上面一行），按 y 分组、按 x 拼
    try:
        rows = [(t or "", float(x), float(y)) for (t, x, y) in _ocr_frame_norm()
                if float(y) < 0.06 and float(x) < 0.40]
    except Exception:                                  # noqa: BLE001
        rows = []
    if not rows:
        return txt
    rows.sort(key=lambda r: (round(r[2], 2), r[1]))
    groups: list[list[tuple]] = []
    for r in rows:
        if groups and abs(groups[-1][-1][2] - r[2]) < 0.012:
            groups[-1].append(r)
        else:
            groups.append([r])
    for g in groups:
        joined = _norm_stage_text("".join(t for (t, _x, _y) in sorted(g, key=lambda r: r[1])))
        if joined and _parse_stage(joined) is not None:
            log.info("阶段行拼接成功（单行 OCR 为空）：%r", joined)
            return joined

    # ★ 2026-12-10（作者裁定）：**解析不出来的残串一律不返回**。
    #   以前这里 `return txt`（哪怕是 '6/13)第一位面战汇' 这种），上层拿它去比 `!= key0`
    #   会得出各种错判（战斗区判不出来、过区判定失效，2026-12-10 实录）。
    #   现在返回空串 ⇒ 上层明确知道"这一帧没读到"，绝不拿错误内容继续。
    if txt:
        log.warning("阶段行读不出有效内容（残串 %r），本帧按「无阶段行」处理", txt)
    return ""


def _canon_station(raw: str) -> str | None:
    """区域名规范化：去尾部装饰、取**最长匹配**的已知关键词；认不出返回 None。

    * 2026-12-10 实测（假过区）：战术退出重进后阶段行读到 `(6/13)第二位面-战斗-`，
      区域名多个 `-` 就被当成新区域 ⇒ 判「阶段推进成功」，而进度 6/13 一点没变。
      这里把 `战斗-` 规范成 `战斗`，两帧 key 相等 ⇒ 不再假过区。
    """
    s = (raw or "").strip()
    for ch in "-|/\\·、，,。.:：;；(（）)[]【】 ":
        s = s.rstrip(ch)
    for k in sorted(STATION_KEYWORDS, key=len, reverse=True):   # 最长匹配优先
        if s == k or s.startswith(k):
            return k
    return None


def _parse_stage(txt: str):
    """阶段行文本 → (序号, 总数, 位面, 区域)；解析不出（含 OCR 残读）返回 None。

    ★ 过渡帧会读到残串 '(1/13)第' 或 '(1/13)第一位面-战'，全角/半角括号也会变 ——
      都比字符串会误判"已推进"。所以：正则必须**完全匹配**，且区域名必须是已知关键词。
    ★ 2026-11-25（M2）：从 ``_stage_key`` 里拆出来，让主循环**只做一次 OCR**、
      既能拿到原文（写进状态机证据）又能拿到解析结果。
    """
    if not txt:
        return None
    # ★ 2026-12-14（FMEA M5 前置）：**全角括号必须在解析前归一** ——
    #   实测冒险帧读到的是 `（2/13）第一位面-冒险`（全角）⇒ 原正则返回 None。
    #   `ocr_text.normalize` 会把它变成半角；放在这一处，所有调用方都受益。
    try:
        from sr_od.app.div_uni.m7a_port.ocr_text import normalize as _nrm_stage
        txt = _nrm_stage(txt)
    except Exception:          # noqa: BLE001
        pass
    m = _STAGE_RE.match(txt)
    if not m:
        return None
    cur, total, plane, station = m.groups()
    station = (station or "").strip()
    if not station:
        return None
    station = _canon_station(station)
    if station is None:
        # ★ 2026-12-10（作者）：区域名 OCR 失败率高，**不再因此丢掉整行** ——
        #   进度只用数字 (cur/total)；(cur,total) 不合法的行仍判无效。
        station = ""
    try:
        _cur_i, _tot_i = int(cur), int(total)
    except ValueError:          # 正则组必是 str，TypeError 若出现是代码写错，必须炸出来
        return None
    if not (1 <= _cur_i <= _tot_i <= 20):        # 数字合法性（阶段行不会超过 20 区）
        return None
    # ★ 2026-11-29 20:2x（r96 假过区根因）：**位面字归一化成 "?"**。
    #   `_stage_key()` 被大量 `!= key0` 用来判"是否过区"，而 OCR 会把「第二位面」
    #   读成「第工位面/第丁位面」⇒ 同一状态下 key 不同 ⇒ 误判"已过区"
    #   （r96：直线走 12 秒什么都没变，却报"已过区"，然后空转到 125 秒 LOOP_ERROR）。
    #   位面本来就不参与进度判断（_progress_key 也丢弃它），界面显示仍用 _stage_text 原文。
    return (cur, total, "?", station)


def _stage_label(key=None) -> str:
    """阶段行的**人话标签**：`6/13·战斗`（数字来自 OCR 的阶段行）。

    作者 2026-12-10：「OCR 也要识别区域数字」——区域号码是判「到第几区」的直接依据，
    日志/证据里必须能一眼看到，不能只打原始 tuple。
    """
    k = key if key is not None else _stage_key()
    if not k:
        return "?/?"
    return "%s/%s·%s" % (k[0], k[1], k[3] or "?")


def _progress_key(key=None):
    """**过区判定专用**键：只保留「进度 + 区域类型」，**丢弃位面**。

    ★ 2026-11-29 17:0x（r83 实录）：日志出现
        `battle 环第 2 轮 approach ⇒ 阶段推进成功（('9','13','一','首领') → ('9','13','二','首领')）`
      可实际进度还是 9/13 —— 位面那一个字 OCR 在「一/二」之间抖动，被当成了"过区成功"。
      这种假成功比失败更危险：它让状态机以为已经过区。
        ★ 2026-12-10（作者）：**只看数字** (cur,total)。区域名 OCR 不稳（同屏读成 战斗 / 战斗- / 战 / 战汇），曾两次造成"假过区"。"""
    k = key if key is not None else _stage_key()
    if not k:
        return None
    return (k[0], k[1])          # ★ 2026-12-10：只用数字，不看中文区域名


def _stage_key(txt: str | None = None):
    """阶段行 → 三元组。`txt` 可传入**本轮已读过**的阶段行文本，避免重复 OCR。

    2026-12-02（作者要求建护栏）：**不再使用时间缓存**。
    时间缓存会把所有"等待阶段行变化"的循环毒化（实测 21 处循环会一直读到旧值，
    于是"按 F 后等待面板出现"永远判失败）。同轮复用一律走这个显式参数。
    """
    """阶段行 → (序号, 总数, 位面, 区域)。"""
    return _parse_stage(txt if txt is not None else _stage_text())


def _stage_key_frame():
    """阶段行 key：优先读**我们自己的帧**裁剪 OCR（~0.3s）；没读到/残串才回退 `_stage_key()`（auto 通道 ~2.9s）。

    ★ 2026-12-30（优化 7，作者「做优化吧」）：`_battle_step` 的开怪循环每尝试一次 `k = _stage_key()`
      （auto 通道 `_stage_text()`）—— 实测 7 次「贴近+平A」光阶段行 OCR 就 ~20s。
      改走 `_stage_text_from_frame(_frame_grab())`（`_our_loop` 用那条；同帧有缓存）。规则同 opt6：
        · parse 成功 → 返回 key；
        · parse 成功 → 返回 key（快路径 ~0.3s）；
        · 其余（裁 OCR 空 / 残串解析不出）→ 回退旧通道 `_stage_key()`（行为不降级）。
    """
    try:
        _t = _norm_stage_text(_stage_text_from_frame(_frame_grab()) or "")
    except Exception:                            # noqa: BLE001
        return _stage_key()
    _k = _parse_stage(_t)
    if _k is not None:
        return _k
    # 裁 OCR 没读到 / 残串解析不出 ⇒ 回退旧通道（auto + 全屏拼碎片）——同 `_stage_text()` 的兜底
    return _stage_key()


def _entered_battle(key0, k) -> bool:
    """**进战判据（唯一实现）**：阶段行内容变了 ⇒ 进战；读不到 ⇒ 必须用战斗 UI 复核。

    ★ 2026-12-14 实机（1/13 战斗区，08:54）：平A 后 OCR 抖了一帧读到 None，
      旧写法 `k is None or k != key0` 直接判「开怪成功」⇒ 16 秒后又判「战斗结束」，
      而**怪根本没打**（门也没开）⇒ 之后一路转圈找门、重置、死循环。
      那天日志还有两条「鼠标移动越界 (1920, 2160)」—— 光标压根没移到画面中间。

    语义：
      * ``k`` 非空 ⇒ 只要与 ``key0`` 不同就算进战；
      * ``k is None``（读不到）⇒ 用 ``_in_battle_now()`` 看战斗 UI 是否真的出现，
        看不到就按「没进战」处理（继续打/继续走），**不许**报成功。
    """
    if key0 is None:
        return False
    if k is not None:
        # ★ 2026-12-30（实机 08:36:50）：**不看区域名** —— `_parse_stage` 在区域名 OCR 认不出时把
        #   station 置 ''（12-10「不丢整行」），下一次读出来变成 '战斗' ⇒ 旧写法 `k != key0`
        #   把「''→战斗」当进战（实际同一区 1/13、怪还睡着 ⇒ 误报「开怪成功」）。
        if (k[0], k[1]) != (key0[0], key0[1]):
            return True
        _s0 = key0[3] if len(key0) > 3 else ""
        _s1 = k[3] if len(k) > 3 else ""
        return bool(_s0 and _s1 and _s0 != _s1)
    try:
        return bool(_in_battle_now())
    except Exception as exc:                 # noqa: BLE001
        log.debug("进战复核失败（按未进战处理）：%s", exc)
        return False

# ---------------------------------------------------------------- 走门
def _door_box(du):
    """返回**可用的**随意门 bbox；YOLO 假阳性一律返回 None。

    ★ 2026-11-24 12:11 实机取证（debug/snap/now.png）：
      ``detect_random_door()`` 返回 ``((1,263),(130,1054))`` —— 一个 129×791、
      紧贴画面左边缘的长条，明显是**墙/柱子**的假阳性。
      上游 ``detect_random_door`` 的 YOLO 阈值只有 0.01（极度宽松），
      拿它当"有门"会：① 一直朝它横移、撞墙；② 命中"门已贴脸"兜底去乱按 F。
      所以这里做几何校验：尺寸不能离谱、宽高比接近方形、不能贴边。
    """
    try:
        box = du.detect_random_door()
    except Exception:                      # noqa: BLE001
        return None
    if not box:
        return None
    (x1, y1), (x2, y2) = box
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return None
    # ★ 2026-11-24 23:02 放宽：原来限 460/380，实测真门贴近时有 675x853 这种尺寸，
    #   被尺寸规则误杀 ⇒ 干脆只留最低限度合理性，真正的安全闸交给 **F 提示**
    #   （M7A 自己就是阈值 0.01 全收，靠"看到 F 才按 F"兜底）。
    reason = None
    # ★ 2026-11-27 01:1x 新负例逼出来的收紧：右侧头像边缘的 72x84 小斑块被当成了门
    #   （fixtures/20261127-011233-cov_auto2_DOOR_NOT_FOUND，框=[[1846,395,1918,479]]）。
    #   之前刻意放宽是为了不误杀"半个在画面外"的真门（实测 57x120 那种），所以
    #   **只拒绝"两个方向都小"的纯小斑块**：57x120 的高 ≥100 仍然放行。
    if w < 100 and h < 100:
        reason = "太小 %dx%d" % (w, h)
    elif h < 30 or h > 1100 or w < 20 or w > 1300:
        reason = "尺寸异常"
    else:
        ratio = h / max(1, w)
        if ratio < 0.35 or ratio > 3.2:
            reason = "宽高比 %.2f" % ratio
        # ★ 2026-11-24 18:23 实机：**不要因为"贴边"就拒绝** ——
        #   真门常常半个在画面外（实测 ((1863,409),(1920,529)) 57x120、比值 2.1，
        #   被"贴边"规则误杀，于是战后三分钟都找不到门）。
        #   贴边的情况交给对齐逻辑处理（横移把它拉到中心即可）。
    if reason:
        # 2026-11-24 12:29：把被拒的框打出来，便于判断是"假阳性"还是"校验过严"
        log.info("门候选被拒（%s）：%r", reason, box)
        return None
    return box


def _f_prompt() -> bool:
    """画面中下方是否出现 **F 交互提示**。

    ★ 2026-11-28 21:2x（作者定的 ×2 规则）：**按帧宽选模板并缩放**，不再固定用 1080 模板。
      · 4K 帧  ⇒ `assets/m7a/images/du_4k/f_4k.png`（74×74，从 4K 真帧按 M7A (1078,595,37,37)×2 切出）
      · 1080 帧 ⇒ 旧模板 `f.png` / `f_4k.png`（历史回归用）
      搜索范围收窄到 M7A 的 `f_wide_box`（×scale），比全屏匹配快一个数量级。
      实测分离度：4K 模板自匹配 1.0000，无提示帧最高 0.4542 ⇒ 阈值 0.75。
    """
    import cv2
    import numpy as np

    from pathlib import Path

    from sr_od.app.div_uni.m7a_port import scaled_params as SP

    frame = _frame_grab()
    if frame is None:
        return False
    fw = frame.shape[1]
    fh = frame.shape[0]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    x1, y1, w1, h1 = SP.crop_px("f_wide_box")
    roi = gray[int(y1 * fh):int((y1 + h1) * fh), int(x1 * fw):int((x1 + w1) * fw)]
    if roi.size == 0:
        return False

    best = 0.0
    # 4K 原生模板：在 4K 帧上按 1.0 用；帧更小时按比例缩小
    tpl_path = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "du_4k" / "f_4k.png"
    tpl = cv2.imread(str(tpl_path), cv2.IMREAD_GRAYSCALE) if tpl_path.is_file() else None
    if tpl is not None:
        k = fw / 3840.0
        side = max(8, int(round(74 * k)))
        t = cv2.resize(tpl, (side, side), interpolation=cv2.INTER_AREA)
        if t.shape[0] < roi.shape[0] and t.shape[1] < roi.shape[1]:
            res = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
            best = max(best, float(res.max()))
    if best >= 0.75:
        return True

    # 兼容旧通路（1080 的 f.png / f_4k 归一化模板）
    from sr_od.app.div_uni.m7a_compat import auto

    for tpl2 in (DOOR_F_TEMPLATE, DOOR_F_TEMPLATE_ALT):
        if tpl2 and auto.find_element(tpl2, "image", 0.9, crop=SP.crop_px("f_icon_box")) is not None:
            return True
    return False


def _door_icon() -> bool:
    """门前景的**交互图标**（door.png 在小裁剪里，M7A 用它确认"到门前了"）。"""
    from sr_od.app.div_uni.m7a_compat import auto
    return auto.find_element(DOOR_TEMPLATE, "image", 0.9, crop=DOOR_ICON_CROP) is not None


def _press_f_series(key0=None, label_hint: str | None = None) -> bool:
    """**只按一次** F，然后验证结果（低频，避免误操作）。

    ★ 2026-11-24 23:56 作者明确要求：**不要高频按 F**，容易误操作。
      原来这里是"连按 5 次"，加上外层 0.2 秒轮询，等于对着界面乱点。
      现在：按一次 → 最多等 3.5 秒看「阶段变化」或「阶段行消失（弹界面）」；
      调用方在未生效时必须**冷却**（见 _walk_until_f_or_stage）。
    """
    # 2026-11-29 12:3x 审查发现5：**所有按 F 路径的唯一闸门**。
    #   原来只有 _walk_f_gated / 门候选两处查白名单，主路径 _walk_until_f_or_stage 只看黑名单
    #   ⇒ r60「反复按阮•梅 F 死循环」的成因仍在。这里统一拦：读不到标签也不按。
    # ★★ 2026-11-30 实测（r123）：走近时 5.5s 读到了 F 提示='事件'，但这里**又重读一次**
    #   得到 ''（角色贴近后提示裁剪区被挤压/遮挡）⇒ 被白名单拒 ⇒ 误判"事件背面"⇒ 白重置。
    #   修法：调用方刚读到的标签（label_hint）直接作为凭据；重读失败时回退到它。
    _hint_ok = bool(label_hint) and _should_press_f(label_hint)
    if _hint_ok:
        # ★ 2026-12-21（作者「一起吧」A）：调用方**刚读到的白名单标签**直接当凭据 ⇒
        #   不再重读两遍 OCR（那 1~2 秒里人滑出门的交互范围 —— 12/13 休整 0320/0321 帧）。
        _lab_now = label_hint
        _label = label_hint
    else:
        _lab_now = ""
        try:
            _lab_now = _prompt_label() or ""
        except Exception as exc:                 # noqa: BLE001
            log.debug('_press_f_series 读标签失败', exc)
            _lab_now = ""
        if not _lab_now and label_hint:
            _lab_now = label_hint
            log.info("按 F：重读标签为空 ⇒ 采用走近时读到的标签 %r", _lab_now)
        if not _should_press_f(_lab_now):
            log.info("按 F 被白名单拒绝：标签=%r（只允许 %s）", _lab_now, F_PRESS_WHITELIST)
            _decide("press_f_gate", label=_lab_now, allowed=False)
            return False
        _label = _prompt_label()
    _decide("press_f_gate", label=_lab_now, allowed=True)
    from sr_od.app.div_uni.m7a_compat import auto
    if key0 is None:
        key0 = _stage_key()
    _decide("press_f", phase="press", label=_label)
    # ★ 2026-11-29 20:3x：**用原始 SendInput**。同一前台窗口下 OneDragon 的
    #   auto.press_key 对游戏无效（ESC 实测：auto 按了面板不开关；原始 SendInput 立刻生效），
    #   而按 F 是过区的最后一步，绝不能因通道问题哑火。
    _send_key_raw("f", up=False)
    time.sleep(0.06)
    _send_key_raw("f", up=True)
    none_streak = 0
    for _ in range(14):   # ★ 2026-11-29 08:5x：事件长文页 7 次点不完（r52 实测 7 次后误判 PANEL_GATE_STUCK），放宽到 14
        time.sleep(0.5)
        # ★ 2026-12-02：等待"变化"的循环必须先作废缓存，否则读到按 F 前的旧阶段行
        _stage_invalidate()
        # ① 先看是否弹出**事件面板**（右上角关闭按钮）—— 这是"交互成功但需要关面板"
        try:
            pos = _event_close_pos()
        except Exception:                    # noqa: BLE001
            pos = None
        if pos is not None:
            log.info("按 F 后弹出事件面板（关闭按钮 @%r）⇒ 交互已触发，先关面板", pos)
            _decide("press_f", phase="result", label=_label, outcome="panel")
            return True
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("按 F 后阶段推进：%r → %r", key0, _stage_text())
            _decide("press_f", phase="result", label=_label, outcome="stage_changed")
            return True
        if k is not None:
            none_streak = 0                  # 2026-11-29 12:3x 审查发现7：必须归零，否则"累计2次"被当"连续2次"
        if k is None:
            none_streak += 1
            # ★ 2026-11-25 19:0x：**别一消失就报成功** —— 面板弹出也会让阶段行消失，
            #   而那次误报导致后面 6 分钟空等。要求"连续 2 次消失且始终没看到面板"才算过场。
            if none_streak >= 2:
                log.info("按 F 后阶段行持续消失且无事件面板（过场/其他界面）⇒ 视为已触发交互")
                _decide("press_f", phase="result", label=_label, outcome="vanished")
                return True
    # ★ 2026-12-02（作者要求建护栏 #24）：**具名失败**，不许只返回 False。
    #   实测 15:58：F 提示=事件、按键通道正常（面板事后确认弹出了），
    #   但因为读阶段行被时间缓存毒化 ⇒ 这里返回 False，调用方以为是"按了没反应"。
    #   现在失败路径带上唯一常量，日志/存证/回放都能精确检索它。
    log.warning("%s：按 F 后 7 秒内既无事件面板也无阶段行变化（label=%r）",
                PRESS_F_NO_EFFECT, _label)
    _decide("press_f", phase="result", label=_label, outcome="no_change",
            code=PRESS_F_NO_EFFECT)
    return False


def _f_prompt_stable(checks: int = 3, interval: float = 0.25) -> bool:
    """F 提示是否**稳定**出现（连续 checks 次里至少 checks-1 次命中）。

    避免把某一帧的偶发高分当成提示，从而误按 F。
    """
    hits = 0
    for _ in range(checks):
        try:
            if _f_prompt():
                hits += 1
        except Exception as exc:                      # noqa: BLE001
            log.debug('_f_prompt_stable 忽略异常', exc)
        time.sleep(interval)
    return hits >= max(1, checks - 1)


def _strafe_step(seconds: float = 1.4, direction: str = "d") -> None:
    """横移一步（A/D）。

    ★ 2026-11-30 作者裁定 A：**事件流程进行中禁止横移** —— 事件就在正前方，
      横移只会把它移出视野（r123 里那些"往错误方向移动"就有关）。
    """
    if _EVENT_FLOW.get("on"):
        log.info("横移被拒绝：事件流程进行中（strafe_step）")
        _decide("move_denied", why="strafe_in_event_flow", fn="_strafe_step")
        return False
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.press_key_down("w")
        auto.press_key_down(direction)
        time.sleep(seconds)
    finally:
        try:
            auto.press_key_up(direction)
            auto.press_key_up("w")
        except Exception as exc:                    # noqa: BLE001
            log.debug('_strafe_step 忽略异常', exc)


# ===================== 目标闭环：以「阶段推进」为唯一目标（2026-11-28 19:4x）=====================
#: 最近一次**闭环重置成功**的时刻（monotonic）。归位要跳过硬重置后的这段窗口，
#: 否则"刚重置完 → 进程启动认为新区域 → 又暂离一次"，用户看到的就是"进去又退出"。
_last_reset_at = 0.0
#: 闭环重置成功后的免归位窗口（秒）
ORIENT_SKIP_AFTER_RESET = 180.0

#: 停滞多少轮后升级为"转向换方向"
ADVANCE_TURN_AFTER = 6
#: 停滞多少轮后升级为"战术退出重来"
ADVANCE_RESET_AFTER = 12


def _observe_for_advance(self) -> dict:
    """**一次性观测**当前局面（只读，不发任何输入）。"""
    from sr_od.app.div_uni.m7a_compat import auto

    auto.take_screenshot()
    bgr = None
    try:
        import cv2
        import numpy as np
        bgr = cv2.cvtColor(np.asarray(auto.screenshot), cv2.COLOR_BGR2RGB)
    except Exception:                        # noqa: BLE001
        bgr = None
    f_ok = False
    label = ""
    try:
        f_ok = bool(_f_prompt())
        label = (_prompt_label() or "") if f_ok else ""
    except Exception as exc:                        # noqa: BLE001
        log.debug('_observe_for_advance 忽略异常', exc)
    box = None
    width = 0
    try:
        box = _find_door_by_eyes(bgr=bgr)
        width = _door_width(box)
    except Exception:                        # noqa: BLE001
        box, width = None, 0
    panel = False
    try:
        panel = bool(_panel_prompt_present())
    except Exception as exc:                        # noqa: BLE001
        log.debug('_observe_for_advance 忽略异常', exc)
    return {
        "stage": _stage_key(),
        "panel": panel,
        "f": f_ok,
        "label": label,
        "door": box,
        "door_w": width,
        "bgr": bgr,
    }


#: 按 F 的**白名单**（作者 2026-11-29 11:2x：白名单制，未列入的一律不点）。
#: 只放**已实机验证需要**的：
#:   · 随意门 —— 过门（2/13→3/13、4/13→5/13 实测）
#:   · 事件   —— 事件交互（超验之镜、剑术练习 实测）
#:   · 战利品 / 结束 / 退出 —— 拾取与结算/离场（作者 2026-11-29 11:3x 明确列为白名单）
#: 未列入的一律不进（药箱/阮•梅/造物调试台…），要用请先给实测证据。
def _note_door_try(sig) -> None:
    """记录「这扇门候选已试过」（供冷却判断用）。

    2026-11-29 12:2x ruff F821：调用点在 2677 行，但同名函数只作为**局部闭包**存在
      于另一个方法内部 ⇒ 运行时 NameError。补模块级实现（幂等，只记日志）。
    """
    log.info("门候选已试：sig=%r", sig)


#: 2026-12-02（护栏 #24）：按 F 后"没生效"的**唯一**具名结论。
#: 调用方/日志/回放都按它检索，避免再把"按了没反应"和"根本没按"混为一谈。
PRESS_F_NO_EFFECT = "BLOCKED_F_NO_EFFECT"

F_PRESS_WHITELIST = (
    "随意门", "事件",
    # ★ 2026-12-30（作者：不识别宝箱，直接绕路去门）：**排除 战利品 / 贵重战利品**（财富区宝箱）——
    #   2026-12-13 曾把它们加进白名单（M7A 也不认宝箱本体、只按 F 提示）；
    #   现在一律不按宝箱的 F 提示（顶层「F 提示优先」分支也随之不再按）。
    "混沌药箱",
    "结束", "退出",
)

#: ★ 2026-12-13（作者裁决）：门闭眼 + 无事件时**先盲走找 F 提示**（模仿战斗区打法）。
#:   依据 M7A `process_battle_stage_finish`：不识别宝箱本体，靠「先走 + 查 F(战利品/混沌药箱)」。
#:   同一区域盲走满这么多步仍无提示 ⇒ 交回 `_search_two_rounds()`（扫圈→重置→BLOCKED）。
_BLIND_WALK_MAX = 6                 #: 普通区盲走预算（步）
#: ★ 2026-12-13（作者口述）：**财富区宝箱多、位置不定** ⇒ 盲走久一点再交搜索。
_BLIND_WALK_MAX_WEALTH = 12


#: ★ 2026-12-20（作者提议）：**越接近门、每步走的时间越短** —— 三级 → 五级。
#:   原实现 `_step_s = 1.0/0.7/0.5`（<300 / <500 / ≥500）：≥500px 一律 0.5s（≈2.5m 步行）→
#:   门宽 800~1000（≈1.5~2m）时每步都越过门；而且**盲走分支**历史上固定 0.5s（不看门宽）。
#:   实测标定：门宽 263 → 0.5s W → 516（约 2.5m/0.5s）；成功按 F 的帧门宽 ≈1450。
#:   width 是 4K 参考空间 px；<=0（没有框）⇒ 0.5（旧默认）。
_DOOR_STEP_TIERS = ((300, 2.0), (500, 1.4), (700, 0.8), (900, 0.5), (1200, 0.3))


def _door_step_s(width) -> float:
    """按门宽（4K px）给「走一步 W」的时长：**越近越短**（远 1.0s → 近 0.15s）。"""
    try:
        w = int(width or 0)
    except Exception:                              # noqa: BLE001
        w = 0
    if w <= 0:
        return 0.5
    for lim, sec in _DOOR_STEP_TIERS:
        if w < lim:
            return sec
    return 0.15


#: 上一步「走一步 W」的标定（after 用下一步的 before —— run48 实测：松键瞬间抓帧测不到位移）
_DOOR_STEP_PREV: dict | None = None
#: ★ 2026-12-31（作者 A）：走门分支「走不动」检测（门宽连续没变 ⇒ 侧移绕开；防被宝箱/造物挡住原地 W）
_DOOR_WALK_STALL: dict = {}


def _door_walk_step(step_s: float, w_before: int) -> int:
    """走一步 W（按门宽分级）；标定分两段打：上一步的 before→本步的 before。

    ★ 2026-12-21（作者「处理 #2」）：**after 不在松键瞬间重测** —— 松键那一刻抓帧，位移还没发生
      （run48 16:21~16:23 的「726→726 / 1021→1020 没动」就是这行测错了时间；真实的 after 是
      下一步的 before：726→815→910→1020→1145）。改成上一步 before→本步 before（零成本，
      还省掉每步一次门锁检测：run48 ×228 ≈ 5.7 分钟）。
    """
    global _DOOR_STEP_PREV
    if _DOOR_STEP_PREV is not None:
        log.info("门步标定：上一步 配置 W %.2fs 实按 %.2fs｜门宽 %d → %d（after=本步 before）",
                 _DOOR_STEP_PREV["step_s"], _DOOR_STEP_PREV["hold"], _DOOR_STEP_PREV["w"],
                 int(w_before or 0))
    _t0 = time.monotonic()
    _send_key_raw("w", up=False)
    try:
        time.sleep(step_s)
    finally:
        # ★ 2026-12-23（run59 12:06 走过门事故的防再犯）：原写法是「按下 W → sleep → 松开 W」线性三行。
        #   当天我 job_kill 正落在 sleep 里（强杀不跑 finally/atexit）→ keyup 没发出 ⇒ W 按着 ~10 s
        #   ⇒ 角色一路走过门。强杀那一路只能靠操作侧「kill 完立刻 release_keys.py」；
        #   这里先包 try/finally，兜住异常路径（中途抛异常也会松 W）。
        _send_key_raw("w", up=True)
    _hold = time.monotonic() - _t0
    _DOOR_STEP_PREV = {"step_s": float(step_s), "hold": _hold, "w": int(w_before or 0)}
    return int(w_before or 0)


#: 盲走计数（键=区域键）
_BLIND_WALK_COUNT: dict = {}

#: ⚠️ 盲走 20 秒的"找门兜底"开关（作者 2026-11-29 12:0x：「干脆直接把兜底去掉」）。
#: False = 战斗/首领区开怪失败后**不再盲走找门**，直接上报，由上层决定归位重试。
#: 理由：盲走会掩盖真实问题（r60/r62 都是靠它"看起来在动"），也不符合"观察-决策-验证"闭环。
WALK_F_BLIND_FALLBACK = False


def _should_press_f(label: str) -> bool:
    """**该不该按 F** 的唯一判据（按标签白名单，不按颜色/形状/距离）。

    ★ 2026-11-28 20:2x 实机（作者手动验证）：
      · 「随意门」——进门；
      · **「事件」——必须按**，否则事件区永远进不去（原来只放行随意门，是这个 bug）；
      · 「战利品 / 药箱」——奖励交互；
      · 「结束 / 退出」——结算/离场；
      · 其它（造物调试台、马桶、游戏机…）**一律不按**，只侧移避开。
    """
    lab = label or ""
    return any(k in lab for k in F_PRESS_WHITELIST)


def _choose_advance_action(obs: dict, blocked: int, no_door: int = 0) -> str:
    """**策略表**：看局面只选一个动作。优先级即"离目标最近的先做"。

    优先级（也是本项目的教训顺序）：
      1. ``dismiss``  —— 有面板先关（不然什么都做不了）
      2. ``press_f``  —— F 标签是「随意门」⇒ 按（唯一允许按 F 的情况）
      3. ``approach`` —— 看见门但**还不够近**（门宽 < F 提示门槛）⇒ 朝它走
      4. ``wait_f``   —— 门已到门槛距离但提示还没出 ⇒ 站住等（别乱动）
      5. ``walk``     —— 视野里没门 ⇒ 直走（F 闸门仍然生效）
      6. ``jiggle``   —— 刚被挡过 ⇒ 先脱困
    """
    if obs.get("panel"):
        return "dismiss"
    if obs.get("f") and _should_press_f(obs.get("label") or ""):
        return "press_f"
    if obs.get("door") is not None:
        # ★★ 2026-11-28 20:0x（作者当场纠正）：**F 提示只在"贴到门"时出现**，不是按门宽。
        #   旧逻辑"门宽 ≥DOOR_PROMPT_MIN_W 就停下等 F" ⇒ 机器人永远停在门前两三米，
        #   等一个不会出现的提示 —— 这就是今天所有"到门口没 F"的真凶。
        #   正确：看到门就一直贴上去；贴住（走不动）才抖动换角度。
        return "jiggle" if blocked >= 2 else "approach"
    if blocked >= 2:
        return "jiggle"
    # ★ 2026-11-28 19:4x（作者："初始角度确实是偏的"⇒"还是得找门啊"）：
    #   看不到门时**不要盲走**：先每 3 次观测转 20° 扫一圈找门，其余时候小幅直走探索。
    #   两者交替 = 既能扫到侧后方的门，又不至于原地打转。
    if no_door % 3 == 0:
        return "scan"
    return "walk"


#: 按 F 交互成功后，出现这些界面就说明**已经过区**（交棒给下一阶段）
HANDOFF_UI_STATES = (
    "station",        # 选择下一站
    "choice",         # 选择祝福/奇物
    "popup_close",    # 获得物品/站点卡升级/方程展开
    "du_home", "du_mode_select", "du_confirm",
    "pause",          # 暂停面板（暂离重进的中途）
)


def _passed_by_interaction(f_ok: bool, stage_key, ui_state: str, in_battle: bool) -> bool:
    """**过区成功判据 ②**：按 F 触发交互后，界面/阶段行已经变了就算过区。

    作者 2026-12-10：日志里已经有「与门的 F 交互」，再加上界面变化，脚本就该知道自己进门了。
    之前的问题：`_press_f_series()` 已经返回 True，但循环丢了返回值 ⇒ 继续走、空耗预算。

    判据（三选一，且必须不在战斗中 —— 战斗中阶段行本来就会消失）：
      ① 界面已切换成下一阶段该有的样子（station / choice / popup / 大厅…）
      ② 阶段行消失（过场/加载）
    都不满足 ⇒ 不算过区（防止「按了 F 但什么都没发生」被误报成功）。
    """
    if not f_ok or in_battle:
        return False
    if (ui_state or "") in HANDOFF_UI_STATES:
        return True
    return stage_key is None


def _advance_stage_loop(self, max_seconds: float = 150.0, tag: str = "advance") -> bool:
    """**目标闭环**：不断"观测→选一个动作→验证阶段是否推进"，直到过区或预算用尽。

    ★ 2026-11-28 19:4x（作者指出）：之前我把"过门"写成**固定流水线**
      （开怪 → 直走 → 找门 → 接近），一旦某一步不适用（门在侧方、布景误检、
      角色没面朝出口）整条流水线就空转。M7A 真正的骨架是**以阶段推进为目标的循环**：
      任务层每 4 秒读一次阶段行、按区域分派；世界层按"区域类型"选一个动作。
      这里的 `_choose_advance_action` 就是那张策略表，"过门"只是其中一个动作。

    闭环要素（对齐 skill `closed-loop-workflow`）：
      · Observe 当轮重读（阶段/面板/F/门/宽度）
      · Choose 只选**一个**动作
      · Act 每个动作都有闭环原语（`_press_f_series` / `_walk_checked` / `_unstick_jiggle`）
      · Verify **阶段键变化**才算过区（按过 F、看到门都不算）
      · Record 每轮一条 receipt
      · 停滞升级：6 轮转 30°、12 轮战术退出一次、两次退出失败 ⇒ 叫人
    """
    import time as _t

    from sr_od.app.div_uni.m7a_compat import auto

    t0 = _t.monotonic()
    k0 = _stage_key()
    blocked = 0
    no_door = 0
    no_progress = 0
    resets = 0
    rounds = 0
    while _t.monotonic() - t0 < max_seconds:
        rounds += 1
        obs = _observe_for_advance(self)
        k = obs["stage"]
        # ★ 2026-12-10（作者：进度只看数字）：**入口早退也必须用进度键**。
        #   原来比原始键 ⇒ 区域名从「读不出」变成「战斗」就报过区（9 秒假成功）。
        _pk_entry, _pk_now = _progress_key(k0), _progress_key(k)
        if _pk_entry is not None and _pk_now is not None and _pk_now != _pk_entry:
            _decide(f"{tag}_loop", phase="passed", rounds=rounds)
            log.info('%s 环第 %d 轮 ⇒ 进度推进（%s → %s）', tag, rounds,
                     _stage_label(k0), _stage_label(k))
            return True
        if obs.get("door") is not None:
            no_door = 0
        else:
            no_door += 1
        action = _choose_advance_action(obs, blocked, no_door)
        moved = None
        try:
            if action == "dismiss":
                _dismiss_panel_verified(self, tag)
            elif action == "press_f":
                f_ok = _press_f_series(k0)
                # ★ 2026-12-10（作者指出）：F 交互成功 + 界面变化 ⇒ 过区成功，别再空走。
                try:
                    from sr_od.app.div_uni.m7a_port import ui_flow as _UF
                    _ui = _UF.detect_state()
                except Exception:                        # noqa: BLE001
                    _ui = ""
                if _passed_by_interaction(f_ok, _stage_key(), _ui, _in_battle_now()):
                    log.info("%s 按 F 交互成功且界面已变化（ui=%s）⇒ 判定过区成功", tag, _ui or "?")
                    # 闭环第 5 条「每轮一条 receipt」：提前 return 也必须记一条（否则台账缺轮次）
                    _receipt({"kind": tag, "round": rounds, "stage": k0, "ui": _ui},
                             "press_f", {"stage_after": _stage_key()}, "passed_by_f")
                    _decide(f"{tag}_loop", phase="passed_by_f", rounds=rounds, ui=_ui)
                    return True
            elif action == "approach":
                # 朝门中心修正朝向，然后**贴着走**（不冲刺，避免一步跨过交互点）
                _turn_to_door(obs["door"], max_steps=1)
                _w_before = obs.get("door_w", 0)
                moved = _walk_checked(0.5, sprint=False)
                # ★ 2026-11-28 20:2x：拿"门宽是否变大"当**正在靠近**的验证（不靠计时/不靠感觉）。
                #   宽度不变且没动 ⇒ 计数，交给 jiggle；宽度变大 ⇒ 清零。
                try:
                    _w_after = _door_width(_find_door_by_eyes())
                except Exception:            # noqa: BLE001
                    _w_after = _w_before
                if _w_after > _w_before + 3:
                    no_progress = 0
                    log.info("接近中：门宽 %d -> %d px", _w_before, _w_after)
                elif moved is False:
                    blocked += 1
            elif action == "wait_f":
                # 理论上不再产生（策略表已删）；保留兜底：轻微前顶一下而不是干等
                moved = _walk_checked(0.3, sprint=False)
            elif action == "walk":
                moved = _walk_checked(0.6, sprint=False)   # 不冲刺：避免从门边滑过
            elif action == "scan":
                _turn_step("after_battle_find_door", "search")                                # 9°/步
                moved = None
            else:                            # jiggle
                _unstick_jiggle()
                moved = True
        except Exception as exc:             # noqa: BLE001
            log.warning("%s 环第 %d 轮动作 %s 异常：%s: %s", tag, rounds, action,
                        type(exc).__name__, exc)
            moved = None
        blocked = blocked + 1 if moved is False else 0

        k2 = _stage_key()
        # ★ 2026-11-29 17:1x：**过区判定不能用原始阶段键** —— 位面那一个字 OCR 在
        #   「一/二」之间抖动（r83 实录 9/13 一→二 被当成过区成功）。用 _progress_key。
        # ★ 2026-12-10（作者）：进度**只看数字** (cur,total)。
        #   区域名 OCR 不稳（战斗/战斗-/战/战汇），曾两次造成假过区；
        #   而本帧读不出阶段行（k2 为空）**不算推进**。
        _pk2 = _progress_key(k2)
        changed = (_pk_entry is not None and _pk2 is not None and _pk2 != _pk_entry)
        _receipt({"kind": tag, "round": rounds, "stage": k,
                  "door_w": obs["door_w"], "f": obs["f"], "label": obs["label"]},
                 action, {"stage_after": k2, "moved": moved},
                 "success" if changed else ("blocked" if moved is False else "clean_noop"))
        if changed:
            log.info("%s 环第 %d 轮 %s ⇒ 阶段推进（%s → %s）", tag, rounds, action,
                 _stage_label(k0), _stage_label(k2))
            return True

        # 停滞升级（闭环第 5 条：升级规则）
        no_progress += 1
        if no_progress >= ADVANCE_RESET_AFTER:
            no_progress = 0
            resets += 1
            if resets > 2:
                log.warning("%s 环连续无进展且已重进 %d 次 ⇒ 升级到人", tag, resets - 1)
                _notify_human(f"{tag} 环无进展",
                              f"阶段={_stage_text()!r}，重进 {resets - 1} 次仍无进展")
                return False
            log.info("%s 环 %d 轮无进展 ⇒ 战术退出重来（第 %d 次）", tag, ADVANCE_RESET_AFTER, resets)
            ok, detail = _reset_position_closed(timeout=60.0)
            _receipt({"kind": tag, "phase": "reset"}, "reset_position",
                     {"ok": ok, "detail": detail}, "success" if ok else "exhausted")
            k0 = _stage_key()
        elif no_progress % ADVANCE_TURN_AFTER == 0:
            log.info("%s 环 %d 轮无进展 ⇒ 转 30° 换方向", tag, no_progress)
            _turn_step("after_battle_find_door", "search")               # 9°/步
    log.warning("%s 环达到时间上限 %.0f 秒仍未过区（%d 轮）", tag, max_seconds, rounds)
    _receipt({"kind": tag, "phase": "timeout", "rounds": rounds}, "loop",
             {"stage": _stage_text()}, "exhausted")
    return False

#: 本进程内**已尝试开怪**的区域键（用于"顺序守卫"）
_ENGAGE_TRIED_AREAS: set = set()

#: 需要"先打怪后找门"的区域类型（作者：所有怪必打）
BATTLE_AREA_TYPES = ("首领", "战斗", "精英")

#: 每周积分奖励**每进程只尝试一次**（避免在大厅反复点）。
_ws_claim_tried = [False]

#: 2026-12-01: 最近一次成功解析到的区域是否为战斗类。
#: 用途：阶段行短暂读空时兜底判「是不是战斗区」——实测普通「战斗」区没有 BOSS 名牌，
#: 只靠画面特征会漏（见 flow 战斗分支里的注释）。
_LAST_BATTLE_AREA = False

#: 2026-12-02（作者裁定 C）：连续这么多步"结论完全相同"⇒ 判卡住并强制重置位置。
#: 与 fsm 的"状态时限"互补：时限治"长时间同一状态"，本判据治"一直重复同一结论"。
SAME_STEP_LIMIT = 8

#: 2026-12-01: **本区已判定无敌人**（首次盲走一轮后仍没见到怪）。
#: 用途：战斗分支让位给"找门/搜索"逻辑 —— 否则每轮都"探针→不走位"⇒ 空转，永远回不到决策表。
#: 实测：23:27 连续跑本区敌人其实已打完（23:05 那场），但战斗分支每轮抢在前面。
def _runtime_state_path():
    """运行期小状态文件（跨进程共享：让 `plan` 预演能读到单步/连续跑留下的判定）。"""
    from pathlib import Path
    return Path(__file__).resolve().parents[5] / "debug" / "runtime_state.json"


def _load_no_target_areas() -> set[str]:
    """从 disk 恢复"本区已判定无敌人"集合（预演是另一进程，必须持久化）。"""
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return set()
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        # ★ 2026-12-15：过滤毒值（"" / 字面量 "None" / "?"开头）——旧代码会把 None 写成 "None"
        return {str(x) for x in (data.get("engage_no_target_areas") or [])
                if str(x).strip() and str(x).strip().lower() != "none" and not str(x).startswith(("?", "|"))}
    except Exception:                                  # noqa: BLE001
        return set()


def _load_probe_budget() -> dict[str, int]:
    """读「小步搜索」计数（落盘，单步跨进程有效）。

    ★ 2026-12-13（作者裁决 A）：原来存在内存 `_SEARCH_COUNT`，而**单步每步是新进程**
      ⇒ 计数归零 ⇒ 永远停在第 1/4 步、永远不报 BLOCKED_NO_DOOR_AFTER_SEARCH（实测 step2/step3）。
    """
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return {}
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        raw_d = data.get("search_counts") or {}
        return {str(k): int(v) for k, v in raw_d.items()}
    except Exception as exc:                           # noqa: BLE001
        log.debug("读取搜索计数失败：%s: %s", type(exc).__name__, exc)
        return {}


def _save_probe_budget(counts: dict[str, int]) -> None:
    """写回「小步搜索」计数（与无敌人记忆共用同一份 runtime_state.json）。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                          # noqa: BLE001
                old = {}
        old["search_counts"] = {str(k): int(v) for k, v in counts.items()}
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                           # noqa: BLE001
        log.debug("保存搜索计数失败：%s: %s", type(exc).__name__, exc)


def _load_engage_tried() -> set[str]:
    """读「本区已尝试开怪」集合（落盘；闸门 ㉗ 抓到的第 4 例）。

    ★ 单步每步新进程：内存 `_ENGAGE_TRIED_AREAS` 会归零 ⇒ 同一区反复开怪。
    """
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return set()
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        return {str(x) for x in (data.get("engage_tried_areas") or [])}
    except Exception as exc:                           # noqa: BLE001
        log.debug("读取开怪尝试集合失败：%s: %s", type(exc).__name__, exc)
        return set()


def _save_engage_tried(areas: set[str]) -> None:
    """写回「本区已尝试开怪」集合。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                          # noqa: BLE001
                old = {}
        old["engage_tried_areas"] = sorted(areas)
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                           # noqa: BLE001
        log.debug("保存开怪尝试集合失败：%s: %s", type(exc).__name__, exc)


def _load_blind_walk() -> dict[str, int]:
    """读「盲走找 F」计数（落盘，单步跨进程有效）。

    ★ 2026-12-13 第三次同类问题：`_SEARCH_COUNT`、居中过冲、`_BLIND_WALK_COUNT` 都吃过
      「单步每步新进程 ⇒ 内存计数归零」的亏（实测 20:38 与 20:41 都报「盲走第 1/12 步」）。
    """
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return {}
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        raw_d = data.get("blind_walk_counts") or {}
        return {str(k): int(v) for k, v in raw_d.items()}
    except Exception as exc:                           # noqa: BLE001
        log.debug("读取盲走计数失败：%s: %s", type(exc).__name__, exc)
        return {}


def _unsupported_area_exit_needed(rows=None, frame=None, stage_text=None) -> str:
    """**未支持区域 ⇒ 退出并结算** 的判别闸；返回区域名，空串=不需要。

    方案见 docs/方案-冒险区退出并结算.md（v2 状态机 + 可拓展 表）。
      L1 状态前提：在局内（阶段行存在）；战斗中阶段行隐藏 ⇒ 自然挡掉
      L2 区域名**精确等于**表内类型，且**无冲突词**
      L3 双源：全屏 OCR 阶段行 / 左上裁剪 —— 两者都有且**不一致**才否决；另一源读空 ⇒ 认
         （实测阶段行 OCR 会抖：`（2/13）第一位面-冒险` ↔ `位面-冒险`（掉数字））
      L4′ 来源一致：与「本次选卡选中的区域名」一致，**且阶段号对得上**（否则当记录过期）

    ★ 便宜路径优先（rows 里没有"位面"行 ⇒ 立刻 return，不抓帧不做裁剪 OCR）。
    ★ 不许调 `_in_battle_now()`（它内部调 `ui_flow.detect_state()` ⇒ 递归）。
    """
    from sr_od.app.div_uni.m7a_port import ui_flow as _UF

    table = getattr(_UF, "UNSUPPORTED_AREA_ACTIONS", None) or {}
    if not table:
        return ""
    try:
        _rows_u = rows
        if _rows_u is None:
            _rows_u = _ocr_frame_norm(frame if frame is not None else _frame_grab())
    except Exception:          # noqa: BLE001
        return ""
    _k_u = None
    _area_rows = ""
    _hit_line = ""
    for (_t_u, _rx_u, _ry_u) in _rows_u:
        if "位面" in (_t_u or ""):
            _hit_line = _t_u or ""
            _k_u = _parse_stage(_t_u)
            if _k_u:
                _area_rows = _k_u[3] or ""
            break
    # ★ 2026-12-15：**rows 里没有带"位面"的行不等于不在局内** ——
    #   实测 4K 帧全屏 OCR 把阶段行读成 `(2/13)`（"第一位面-冒险"整段丢了），
    #   而 crop `_stage_text_from_frame` 读得出 `（2/13）第一位面-冒险`。
    #   所以：rows 没命中时**允许第二源（stage_text）单独成立**；两源都有才要求一致。
    _area_crop = ""
    if stage_text is not None:
        _k_c = _parse_stage(stage_text) if stage_text else None
        _area_crop = (_k_c[3] if _k_c else "") or ""
        if _k_u is None and _k_c is not None:
            _k_u = _k_c
    if not _hit_line and not _area_crop:
        return ""                      # 两源都没有阶段行 ⇒ 不在局内（或战斗/面板）
    if not _area_rows and _hit_line:
        # 阶段行 OCR 掉了数字（实测 `位面-冒险`）⇒ 仍按"位面 + 表内类型名"认
        for _nm_t in table:
            if _nm_t in _hit_line:
                _area_rows = _nm_t
                break
    # 第二源（另一路）：rows 没命中时，才去裁剪 OCR
    if _area_crop == "" and _area_rows:
        try:
            _frame_u = frame if frame is not None else _frame_grab()
            _txt_u = _stage_text_from_frame(_frame_u) if _frame_u is not None else ""
            _k_c = _parse_stage(_txt_u) if _txt_u else None
            _area_crop = (_k_c[3] if _k_c else "") or ""
        except Exception:          # noqa: BLE001
            _area_crop = ""
    if _area_rows and _area_crop and _area_rows != _area_crop:
        return ""                      # 两源不一致 ⇒ 不信（宁可漏）
    _area_u = _area_rows or _area_crop
    if not _area_u or _area_u not in table:
        return ""
    # L2 冲突词否决
    for _other in STATION_KEYWORDS:
        if _other != _area_u and _other in _area_u:
            return ""
    # L4′ 来源一致（带阶段号）
    try:
        _meta_u = _load_last_selected_meta() or {}
    except Exception:          # noqa: BLE001
        _meta_u = {}
    _last_u = str(_meta_u.get("area") or "")
    _exp_u = str(_meta_u.get("expect_cur") or "")
    _cur_u = str(_k_u[0]) if _k_u else ""
    if _last_u and _exp_u and _exp_u == _cur_u and _last_u != _area_u:
        return ""
    return _area_u

def _load_last_selected_meta() -> dict:
    """读「上次选卡」的记录：`{area, expect_cur}`（expect_cur = 选卡后应进入的阶段号）。"""
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return {}
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        m = data.get("last_selected_meta") or {}
        return m if isinstance(m, dict) else {}
    except Exception:                          # noqa: BLE001
        return {}


def _load_last_selected_area() -> str:
    """读「上次选卡选中的区域名」（兼容旧键 last_selected_area）。"""
    try:
        m = _load_last_selected_meta()
        if m.get("area"):
            return str(m.get("area"))
    except Exception:                          # noqa: BLE001
        pass
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return ""
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        return str(data.get("last_selected_area", "") or "")
    except Exception:                          # noqa: BLE001
        return ""


def _save_last_selected_area(name: str, expect_cur=None) -> None:
    """写「上次选卡选中的区域名」+ 它应进入的阶段号。

    * 2026-12-15：**必须带阶段号** —— 否则读档/换一局时旧记录会误 veto 真冒险区
      （实测：runtime_state 里残留 `last_selected_area='战斗'`，把真冒险区判成"不是"）。
    """
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                  # noqa: BLE001
                old = {}
        old["last_selected_area"] = str(name or "")
        old["last_selected_meta"] = {
            "area": str(name or ""),
            "expect_cur": (str(expect_cur) if expect_cur is not None else ""),
        }
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                   # noqa: BLE001
        log.debug("保存 last_selected_area 失败：%s: %s", type(exc).__name__, exc)


def _save_blind_walk(counts: dict[str, int]) -> None:
    """写回「盲走找 F」计数（与无敌人/搜索计数共用 runtime_state.json）。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                          # noqa: BLE001
                old = {}
        old["blind_walk_counts"] = {str(k): int(v) for k, v in counts.items()}
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                           # noqa: BLE001
        log.debug("保存盲走计数失败：%s: %s", type(exc).__name__, exc)


def _revoke_no_target(key: str) -> None:
    """看见敌人 ⇒ 撤销「本区无敌人」标记（内存 + 落盘）。

    ★ 2026-12-15（9/13 首领卡点）：no_target 一旦落盘就永远不再开怪（10104 行），
      而它来自「首次进区盲走 3 秒没看到」（人正对着一扇锁门，怪在背后）。
      只要此后任一帧**看见敌人名牌 / 等级行**，就把这个错误标记作废。
    """
    if not key:
        return
    try:
        if key in _ENGAGE_NO_TARGET_AREAS:
            _ENGAGE_NO_TARGET_AREAS.discard(key)
            _save_no_target_areas(_ENGAGE_NO_TARGET_AREAS)
            log.info("撤销「本区无敌人」标记：%s（看见敌人）", key)
    except Exception as exc:                           # noqa: BLE001
        log.debug("撤销 no_target 失败：%s: %s", type(exc).__name__, exc)


def _save_no_target_areas(areas: set[str]) -> None:
    """把集合写回 disk（失败只记日志，不影响主流程）。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                          # noqa: BLE001
                old = {}
        old["engage_no_target_areas"] = sorted(areas)
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                           # noqa: BLE001
        log.debug("保存运行期状态失败：%s: %s", type(exc).__name__, exc)
def _load_overshoot() -> dict:
    """读居中「过冲/翻转」状态（键=区域键；单步跨进程有效）。"""
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return {}
        data = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        raw_c = data.get("center_overshoot") or {}
        out = {}
        for k, v in raw_c.items():
            if isinstance(v, dict):
                out[str(k)] = {"prev_err": v.get("prev_err"), "scale": float(v.get("scale", 1.0))}
        return out
    except Exception as exc:                           # noqa: BLE001
        log.debug("读取居中状态失败：%s: %s", type(exc).__name__, exc)
        return {}


def _save_overshoot(state: dict) -> None:
    """写回居中状态（与无敌人记忆/搜索计数共用 runtime_state.json）。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                          # noqa: BLE001
                old = {}
        old["center_overshoot"] = {str(k): v for k, v in state.items()}
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:                           # noqa: BLE001
        log.debug("保存居中状态失败：%s: %s", type(exc).__name__, exc)



#: 2026-12-01: **本区已判定无敌人**（首次盲走一轮后仍没见到怪）。
#: 用途：战斗分支让位给"找门/搜索"逻辑 —— 否则每轮都"探针→不走位"⇒ 空转，永远回不到决策表。
#: 实测：23:27 连续跑本区敌人其实已打完（23:05 那场），但战斗分支每轮抢在前面。
#: **持久化到 debug/runtime_state.json**：`plan` 预演是独立进程，不持久化就永远看不到让位。
_ENGAGE_NO_TARGET_AREAS: set[str] = _load_no_target_areas()


#: 最近一次成功识别到的区域类型（区域名 OCR 失败时沿用，避免「战斗区」变成「普通区」）
_LAST_AREA_TYPE = {"type": "", "key": None}


def _remember_area_type(key) -> None:
    """记下最近一次识别到的区域类型（供 station OCR 失败时沿用）。"""
    if not key or len(key) < 4 or not key[3]:
        return
    if _LAST_AREA_TYPE.get("key") != (key[0], key[1]):
        _LAST_AREA_TYPE["type"] = key[3]
        _LAST_AREA_TYPE["key"] = (key[0], key[1])


def _area_needs_engage_first(stage_text: str | None = None) -> bool:
    """当前区域是不是"必须先开怪"的类型。

    :param stage_text: 本步开头已读到的阶段行文本（`_flow_step_once_raw(stage_text=...)` 传下来）；
        None = 没传（单步/影子/其它调用方）→ 照旧现读 `_stage_key()`。
    """
    try:
        k = _stage_key(stage_text)
        if k is None:
            return False
        _remember_area_type(k)
        _t = k[3] or _LAST_AREA_TYPE.get("type") or ""
        return any(t in _t for t in BATTLE_AREA_TYPES)
    except Exception:                        # noqa: BLE001
        return False


def _current_area_key(stage_text: str | None = None) -> str:
    k = _stage_key(stage_text)
    if k is None:
        return ""
    return f"{k[0]}/{k[1]}|{k[3] or ''}"


def _order_guard_blocks_walk() -> bool:
    """顺序守卫：战斗/首领区**未尝试开怪**就想走门 ⇒ 拦下。

    ★ 2026-11-29 13:3x（作者："以后遇到问题一定要反思如何预防"）：
      注释里写"先直走再谈开怪"，代码就真的先走了 8 秒，把怪走过去两次。
      这条守卫让"顺序写反"在运行时**直接报错并拒绝执行**，而不是默默走错。
    """
    key = _current_area_key()
    # ★ 2026-11-29 16:1x **改口**（r77exit 实测 + 作者口径）：
    #   之前我按"非必要不要按方向键"把**已清场区域一律禁走**，结果"打完首领→看到门(296px)
    #   →被判顺序违规 → 一通重置 → blocked"。这是把两条规则混在一起了：
    #     · 禁止的是**漫游/巡逻/扫场**（无目标乱走）；
    #     · **看到门就走向门是必须的**（move_policy: approach_door 允许走位）。
    #   所以清场区放行"走向门"，漫游由 _exit_door_strict 内部保证不做。
    if _CLEARED_AREA and key == _CLEARED_AREA:
        return False
    if not _area_needs_engage_first():
        return False
    if key in (_ENGAGE_TRIED_AREAS | _load_engage_tried()):
        return False
    log.error("顺序违规：区域 %r 还没尝试开怪就想走门 ⇒ 拒绝（作者规则：所有怪必打）",
              key)
    _decide("order_violation", step="walk_before_engage", area=key)
    return True


#: 已清场区域（由 _our_battle_stage 登记）。清场后**禁止按方向键**（作者 2026-11-29）。
#: 清场标记落盘文件（进程重启后会丢内存变量 —— 2026-11-29 实测：重启后又去开怪 60 秒）
_CLEARED_FILE = None


def _cleared_path():
    global _CLEARED_FILE
    if _CLEARED_FILE is None:
        from pathlib import Path

        p = Path(__file__).resolve().parents[5] / "debug" / "state"
        p.mkdir(parents=True, exist_ok=True)
        _CLEARED_FILE = p / "cleared_area.txt"
    return _CLEARED_FILE


def _mark_area_cleared(key: str) -> None:
    """登记"这个区域已清场"（内存 + 落盘）。**空 key 拒绝写**（2026-12-15 卡点）。"""
    global _CLEARED_AREA
    key = _cleared_key_of(key)
    if not key:
        log.warning("清场标记：区域键为空（阶段行没读到）⇒ **不落盘**")
        return
    _CLEARED_AREA = key
    try:
        _cleared_path().write_text(key, encoding="utf-8")
        log.info("清场标记已落盘：%s", key)
    except Exception as exc:                 # noqa: BLE001
        log.warning("清场标记落盘失败：%s", exc)


def _cleared_key_of(key) -> str:
    """把区域键规整成"清场判定"用的形式：**去掉位面位**。

    ★ 2026-12-15（9/13 首领卡点）：`_stage_key()` 读不到阶段行时返回 None ⇒
      旧代码走 str(key) 得到字面量 "None" 并**落盘**成清场标记 ⇒ 之后任何一帧
      读空阶段行都会 `_cleared_key_of("None") == "None"` ⇒ 误判「已清场」⇒ boss 活着却
      不再开怪（实机 20:26:26「本区域已清场（首领已击败）⇒ 直接找门」）。
      现在：None / 空串 / 字面量 "None" ⇒ 一律返回空串（=无效），由调用方拒绝落盘。

    ★ 2026-11-29 16:3x r79 实测：同一条阶段行 OCR 交替给出「第一位面/第二位面」
      （那是个装饰字符），导致 ('9','13','一','首领') 与 ('9','13','二','首领')
      被当成两个区域 ⇒ 已清场的首领会**再盲走 20 秒开怪**。
      清场判定只关心 "进度 + 区域类型"，位面不参与。
    """
    if key is None:
        return ""
    if isinstance(key, str) and (not key.strip() or key.strip().lower() == "none"):
        return ""
    parts = list(key) if isinstance(key, (list, tuple)) else str(key).replace("(", "").replace(")", "").split(",")
    parts = [str(p).strip().strip("'\"") for p in parts]
    if len(parts) >= 4:
        return f"{parts[0]}/{parts[1]}|{parts[3]}"
    return str(key)


def _is_area_cleared(key: str) -> bool:
    """该区域是否已清场（内存或磁盘）。**空 key 永远 False**（2026-12-15 卡点）。"""
    global _CLEARED_AREA
    key = _cleared_key_of(key)
    if not key:
        return False
    if _cleared_key_of(_CLEARED_AREA) == key if _CLEARED_AREA else False:
        return True
    try:
        disk = _cleared_path().read_text(encoding="utf-8").strip()
    except Exception:                        # noqa: BLE001
        disk = ""
    if disk and _cleared_key_of(disk) == key:
        _CLEARED_AREA = key
        return True
    return False


_CLEARED_AREA = ""
def _walk_f_gated(seconds: float, key0=None) -> str:
    """按住 **W（不冲刺）** 前进；见到 F 提示就**立刻**按 F，并照 M7A 补 S+F。

    严格对位 M7A `diver.py:442~498` 的 `forward_until`：

        keyDown('w')
        while 超时:
            get_screen()
            if check_f(check_text=0):        # 任何 F 提示
                keyUp('w')                   # ① 立刻松 W（不停稳、不等）
                if check_f(text_list):       # ② 是「随意门/结束/退出」
                    press('f')               # ③ 马上按 F
                    press('s', 0.2)          # ④ 后退一小步（冲刺惯性会滑过门）
                    press('f')               # ⑤ 再按一次 F
                    sleep(1); return 1

    ★ 2026-11-28 19:3x 实机踩的两个坑（都已改掉）：
      · 我们**按了 shift 冲刺** ⇒ 0.2s 采样跨度约 2 米，直接从门边滑过去；
        M7A 的 `forward_until` **只按 W**，速度慢、不会冲过。
      · 我们"停稳 0.6 秒再确认提示" ⇒ 那时人已滑出交互范围、提示消失；
        M7A 是**松键当帧就按 F**，再 S+F 兜一次。

    返回 ``f_pressed`` / ``blocked`` / ``timeout``（是否真过区由调用方验阶段键）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    if _order_guard_blocks_walk():
        return "refused"

    key0 = key0 if key0 is not None else _stage_key()
    deadline = time.monotonic() + seconds
    prev_sig = _screen_sig()
    still_since = time.monotonic()
    _last_ocr = 0.0
    auto.press_key_down("w")
    try:
        while time.monotonic() < deadline:
            time.sleep(0.2)
            # ★ 2026-11-29 13:2x（作者：所有怪必打）：走门途中**一出现名牌就停**，
            #   返回 "enemy_seen" 交给上层开怪 —— 绝不再"从怪旁边插肩而过"。
            _enemy_seen = _see_enemy_fast()
            if not _enemy_seen and time.monotonic() - _last_ocr >= 1.0:
                _last_ocr = time.monotonic()
                _enemy_seen = _see_enemy_fast_or_ocr()   # 快模板漏 boss 名牌 → OCR 兜底（作者 B）
            if _enemy_seen:
                auto.press_key_up("w")
                log.info("直走途中看到敌人名牌 ⇒ 立刻停下（不找门，先打怪）")
                _decide("walk_f", phase="enemy_seen")
                return "enemy_seen"
            if _f_prompt():
                auto.press_key_up("w")
                lab = ""
                try:
                    lab = _prompt_label() or ""
                except Exception:            # noqa: BLE001
                    lab = ""
                # ② 纯白名单：只对 F_PRESS_WHITELIST 里的标签按 F。
                #    ★ 2026-11-29 11:2x：去掉 `or (not lab)` —— 读不到标签也按 F
                #      与白名单制冲突（宁可这轮不按，下一轮 0.2s 后再读）。
                if _should_press_f(lab):
                    log.info("直走途中 F「%s」⇒ 立刻按 F + S0.2 + F（M7A 原文顺序）", lab or "(无标签)")
                    _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True)                       # ③ 马上按
                    time.sleep(0.15)
                    auto.press_key_down("s")                  # ④ 后退一小步
                    time.sleep(0.2)
                    auto.press_key_up("s")
                    _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True)                       # ⑤ 再按一次
                    time.sleep(1.0)
                    k1 = _stage_key()
                    _decide("walk_f", label=lab, stage_after=k1)
                    if key0 is not None and k1 != key0:
                        _receipt({"kind": "walk_f", "stage_before": key0},
                                 "press_f + s0.2 + f", {"stage_after": k1}, "success")
                        return "f_pressed"
                    _receipt({"kind": "walk_f", "stage_before": key0},
                             "press_f + s0.2 + f", {"stage_after": k1, "label": lab}, "blocked")
                else:
                    # 不是门：不按，侧移一次避开
                    log.info("F「%s」不是随意门 ⇒ 不按，侧移避开", lab)
                    try:
                        _strafe_checked("d", 0.4)
                    except Exception as exc:            # noqa: BLE001
                        log.debug('_walk_f_gated 忽略异常', exc)
                auto.press_key_down("w")
                continue
            sig = _screen_sig()
            if sig and prev_sig and _sig_diff(prev_sig, sig) < 0.6:
                if time.monotonic() - still_since >= 1.6:
                    _decide("walk_f", result="blocked", seconds=round(seconds, 1))
                    return "blocked"
            else:
                still_since = time.monotonic()
            prev_sig = sig
    finally:
        auto.press_key_up("w")
        auto.press_key_up("shift")
    return "timeout"



def _exit_route_m7a(self, rounds: int = 4, walk_seconds: float = 12.0) -> bool:
    """**M7A 纯过区路线**：直走 + 见 F 就按 → 走不动就抖动 → 不行转 90° 再来，最多 ``rounds`` 轮。

    为什么不再依赖门视觉
    --------------------
    19:0x 实机结论：这个商店街区域有**猫形吉祥物海报（大圆眼 + 粉色）**和装饰门，
    "两只白眼 + 粉色"仍会误检；8 方向扫门 + 4 轮候选耗掉 6 分钟仍原地。
    而 M7A 从头到尾**不认门**：`forward_until` 一路走 + `check_f(check_text=0)` 见到提示就按。

    每轮结束都**用阶段键验证**（闭环纪律：不许把"看到门/按过 F"当成功）。
    """
    for r in range(max(1, rounds)):
        k0 = _stage_key()
        log.info("M7A 路线 第 %d/%d 轮：直走 %.0f 秒 + 轮询 F（阶段=%r）",
                 r + 1, rounds, walk_seconds, None if k0 is None else k0[3])
        res = _walk_f_gated(walk_seconds, k0)
        k1 = _stage_key()
        if k0 is not None and k1 != k0:
            _decide("exit_route", phase="passed", rounds=r + 1, how=res)
            log.info("M7A 路线过区成功：%r → %r", k0, k1)
            return True
        if res == "blocked":
            log.info("直走被挡 ⇒ 抖动脱困后继续")
            _unstick_jiggle()
        # 换方向再来（M7A 的"战术退出"之外的兜底；这里先转 90°）
        if r + 1 < rounds:
            for _ in range(2):
                _turn_step("after_battle_find_door", "search")   # 2×9°（原 90° 一次到位）
            time.sleep(0.3)
    _decide("exit_route", phase="exhausted", rounds=rounds)
    _receipt({"kind": "exit_route", "rounds": rounds}, "walk+F x N",
             {"stage": _stage_text()}, "exhausted")
    log.warning("M7A 路线 %d 轮都没过区", rounds)
    return False


def _walk_until_f_or_stage(self, max_seconds: float = 20.0, sprint: bool = True) -> bool:
    """按住 W 连续前进，期间**高频轮询 F 提示**；出现就按 F，阶段变化即成功。

    ★ 2026-11-24 18:xx 定案（照 M7A ``process_random_door`` 的真做法）：
      它对齐一次之后就**一直按着 W**，循环里只查 `f.png`(F 提示) 与阶段图标，
      **不依赖门框一直在视野里**。我们之前是"每 0.45 秒松开 W 重新找门框"，
      一旦贴近门、门出画，就被判成"门丢了"而放弃 —— 这正是"门闪一下就丢"的由来。
      本函数不需要门框：一路走 + 查 F，命中就按 F。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()

    def advanced() -> bool:
        k = _stage_key()
        return k is not None and key0 is not None and k != key0

    def f_prompt() -> bool:
        # ★ 2026-11-25 19:4x：原来只查旧模板 DOOR_F_TEMPLATE —— 它在本机 4K 归一化帧上只有
        #   0.888（阈值 0.9）⇒ 这里永远"看不到 F 提示"（长距扫场 20 秒从未命中就是这么来的）。
        #   改用 _f_prompt()（新旧模板取或，M1 回归 13/13 验证）。
        return _f_prompt()

    log.info("连续前进 %.0f 秒，其间轮询 F 提示（不依赖门框）", max_seconds)
    _decide("sweep", phase="start", max_seconds=max_seconds)
    _send_key_raw("w", up=False)
    if sprint:
        _send_key_raw("shift", up=False)
    hit = False
    # ★ 2026-11-25 19:4x 实机：扫场 3 方向×20 秒后，同一扇门的屏幕签名 (766,604,830) 反复出现
    #   ⇒ 角色其实是**顶着栏杆/花坛原地走**。这里补一段"受阻检测 + 转向换路"。
    _sweep_blocked = 0
    _sweep_prev = _screen_sig()
    _sweep_next_check = time.monotonic() + 1.0
    _sweep_visual_next = time.monotonic() + 2.0
    try:
        deadline = time.monotonic() + max_seconds
        while time.monotonic() < deadline:
            time.sleep(0.2)
            if time.monotonic() >= _sweep_next_check:
                _sweep_next_check = time.monotonic() + 1.0
                _sweep_sig = _screen_sig()
                _d = _sig_diff(_sweep_prev, _sweep_sig)
                _sweep_prev = _sweep_sig
                # ★ 2026-11-25 20:0x 实测修正：原来用 diff<1.5 判"被挡"，但**贴着墙/门走**
                #   时画面差本来就只有 1.0~1.5（看不到位移）⇒ 误判、疯狂转向、反而原地打转。
                #   只有 diff<0.5（几乎完全静止，通常是 UI/暂停/卡死）才算被挡，且要连续 3 次。
                if _d < 0.5:
                    _sweep_blocked += 1
                    log.info("前进受阻（第 %d 次，画面差 %.2f）", _sweep_blocked, _d)
                    if _sweep_blocked >= 3:
                        # ★ 2026-11-25 20:2x：先试**侧移沿墙滑行**（楼梯/栏杆场景直线必被挡），
                        #   侧移左右各一次都无效才转向。
                        if _sweep_blocked == 3:
                            log.info("连续受阻 ⇒ 先向右侧移 1.4 秒（沿障碍滑行）")
                            _send_key_raw("w", up=True)
                            if sprint:
                                _send_key_raw("shift", up=True)
                            if not _strafe_checked("d", 1.4):
                                log.info("右侧滑行无效（画面没平移）⇒ 下一轮改左侧")
                            _send_key_raw("w", up=False)
                            if sprint:
                                _send_key_raw("shift", up=False)
                        elif _sweep_blocked == 4:
                            log.info("仍受阻 ⇒ 向左侧移 1.4 秒")
                            _send_key_raw("w", up=True)
                            if sprint:
                                _send_key_raw("shift", up=True)
                            if not _strafe_checked("a", 1.4):
                                log.info("左侧滑行也无效（画面没平移）⇒ 交给转向")
                            _send_key_raw("w", up=False)
                            if sprint:
                                _send_key_raw("shift", up=False)
                        else:
                            _ang = 0.24 if _sweep_blocked == 5 else (0.48 if _sweep_blocked == 6 else 0.75)
                            log.info("侧移无效（第 %d 次）⇒ 松开 W 转向约 %.0f°",
                                     _sweep_blocked, _ang / 0.24 * 35)
                            _send_key_raw("w", up=True)
                            if sprint:
                                _send_key_raw("shift", up=True)
                            _turn_ctx("door_in_view_center", "fine", _ang)
                            time.sleep(0.3)
                            _send_key_raw("w", up=False)
                            if sprint:
                                _send_key_raw("shift", up=False)
                        _sweep_blocked_total = locals().get("_sweep_blocked_total", 0) + 1
                        if _sweep_blocked_total >= 9:
                            log.warning("连续受阻 %d 次 ⇒ 放弃本段扫场（交给上层换策略）",
                                        _sweep_blocked_total)
                            return False
                        _sweep_blocked = 0
                        _sweep_prev = _screen_sig()
                else:
                    _sweep_blocked = 0
                # ★ 2026-11-26 20:2x：走的过程中**每 ~2 秒**查一次视觉门。
                #   夜景区出口常在我们"路过"的视野里，只靠 F 提示（近距离才亮）会漏。
                if time.monotonic() >= _sweep_visual_next:
                    _sweep_visual_next = time.monotonic() + 2.0
                    _vbox = _find_random_door_visual()
                    if _vbox is not None:
                        log.info("长距扫场途中**视觉**看到随意门 ⇒ 停下返回（交给上层接近）")
                        hit = True
                        return True
            if f_prompt():
                # ★ 低频：先确认提示稳定（2/3 次），再按**一次**
                if _f_prompt_stable(3, 0.25):
                    # ★ 2026-11-25 19:4x：造物调试台的 F 提示会一直亮，扫场经过时若还按 F
                    #   就会"开面板→关→再按"死循环（实测每 12 秒一轮）。已处理过的目标一律不按。
                    if _any_handled_in_view(self):
                        log.info("F 提示来自已处理过的交互目标 ⇒ 不按，继续前进")
                        time.sleep(1.0)
                        continue
                    _lab = _prompt_label()
                    if _is_craft_device(_lab):
                        log.info("F 提示来自「%s」（加权奇物台座）⇒ 不按，继续找事件/出口", _lab)
                        time.sleep(1.0)
                        continue
                    _send_key_raw("w", up=True)
                    if sprint:
                        _send_key_raw("shift", up=True)
                    log.info("F 提示稳定出现 ⇒ 按一次 F")
                    if _press_f_series(key0):
                        for _b in (getattr(self, "detect_events", lambda: [])() or []):
                            _mark_ev(_b)
                        return True
                    log.info("按 F 未生效 ⇒ 冷却 4 秒（避免高频误操作）")
                    time.sleep(4.0)
                    _send_key_raw("w", up=False)
                    if sprint:
                        _send_key_raw("shift", up=False)
                    continue
            if advanced():
                hit = True
                return True
    finally:
        _send_key_raw("w", up=True)
        if sprint:
            _send_key_raw("shift", up=True)
    if advanced():
        return True
    _decide("sweep", phase="end", hit=bool(hit), seconds=max_seconds)
    return hit
_CAMERA_GAIN = None


def _camera_gain():
    """相机增益单例（counts/px，在线标定，落盘 debug/state/camera_calib.json）。"""
    global _CAMERA_GAIN
    if _CAMERA_GAIN is None:
        from pathlib import Path as _P

        from sr_od.app.div_uni.m7a_port.camera_calib import CameraGain

        store = _P(__file__).resolve().parents[5] / "debug" / "state" / "camera_calib.json"
        _CAMERA_GAIN = CameraGain(store)
    return _CAMERA_GAIN


def _door_template_paths():
    """五档整门模板（作者逐距离手工裁剪标定）。"""
    from pathlib import Path

    base = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "du_4k"
    names = ("door_4k_far.png", "door_4k_midfar.png", "door_4k_mid.png",
             "door_4k_midnear.png", "door_4k_near.png",
             # ★ 2026-12-18：**闭眼（Zzz）门** —— 睁眼模板对它只有 0.36~0.41（<0.50）⇒
             #   铸造区（3/13）的闭眼门被判「不是门」→ 门态 unknown → 盲走/SEARCH/重置死循环。
             #   模板来自 debug/frames/20261218/1412_185228.jpg 的粉色门体（440x504 @1025,550）。
             "door_4k_closed.png",
             # ★ 2026-12-18：**近距闭眼门** —— 人贴到门前时门占满屏、顶部被裁，中距闭眼模板只有 0.37
             #   （run39 20:45~20:48，门 1361x1685）。模板取 frame 1440_204703 的 (830,0)-(2150,1430)。
             "door_4k_closed_near.png")
    return [base / n for n in names if (base / n).is_file()]


_DOOR_TPL_CACHE = {}

# ★ 2026-12-13（作者裁决 A）：默认阈值 0.65 → **0.50**。
#   实测 6 帧：真门 0.803 / 0.703 / **0.611**（贴脸）；无门帧 0.384 / 0.358 / **0.326**（招财猫招牌）。
#   0.65 会把贴脸门漏掉（0.611），0.50 与两侧都有 ≥0.11 余量。
def _find_door_by_templates(bgr=None, min_score: float = 0.50):
    """用**整门模板**找门（两段式：粗搜 + 全分辨率精修），返回 (box, score, tpl_name)。

    ★ 性能教训（2026-11-29 19:4x）：先把 5 模板 × 18 尺度直接在 **3840×2160 全帧**上跑，
      单次 **15.8 秒** —— 完全不能用在流程里。改成两段式后 ~0.4 秒：
        ① 粗搜：整帧缩到 1/4（960×540），模板尺度同步缩放到 1/4 ⇒ 每次匹配都很便宜；
        ② 精修：只在粗搜命中的小 ROI 上，用全分辨率试 ±0.06 的 5 个尺度。
    """
    import cv2

    if bgr is None:
        bgr = _frame_grab()
    if bgr is None:
        return None, 0.0, ""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (gray.shape[1] // 4, gray.shape[0] // 4), interpolation=cv2.INTER_AREA)
    best = (0.0, None, "", None, 0.0)
    for p in _door_template_paths():
        key = str(p)
        tg = _DOOR_TPL_CACHE.get(key)
        if tg is None:
            img = cv2.imread(key, cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            _DOOR_TPL_CACHE[key] = img
            tg = img
        for s_ in _DOOR_TPL_SCALES:
            w, h = int(tg.shape[1] * s_ * 0.25), int(tg.shape[0] * s_ * 0.25)
            if w < 24 or h < 24 or w >= small.shape[1] or h >= small.shape[0]:
                continue
            tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
            _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(small, tt, cv2.TM_CCOEFF_NORMED))
            if mx > best[0]:
                best = (float(mx), p, tg, loc, s_)
    if best[1] is None or best[0] < 0.35:
        return None, best[0], ""
    _, p, tg, loc, s0 = best
    cx, cy = loc[0] * 4, loc[1] * 4
    pad = max(80, int(tg.shape[1] * s0 * 0.35))
    x0 = max(0, cx - pad); y0 = max(0, cy - pad)
    x1 = min(gray.shape[1], cx + int(tg.shape[1] * s0) + pad)
    y1 = min(gray.shape[0], cy + int(tg.shape[0] * s0) + pad)
    roi = gray[y0:y1, x0:x1]
    fine = (0.0, None, s0)
    for k in (-0.06, -0.03, 0.0, 0.03, 0.06):
        s_ = s0 + k
        if s_ <= 0.2:
            continue
        w, h = int(tg.shape[1] * s_), int(tg.shape[0] * s_)
        if w < 40 or h < 40 or w >= roi.shape[1] or h >= roi.shape[0]:
            continue
        tt = cv2.resize(tg, (w, h), interpolation=cv2.INTER_AREA)
        _, mx, _, loc2 = cv2.minMaxLoc(cv2.matchTemplate(roi, tt, cv2.TM_CCOEFF_NORMED))
        if mx > fine[0]:
            fine = (float(mx), (x0 + loc2[0], y0 + loc2[1], w, h), s_)
    if fine[1] is None or fine[0] < min_score:
        return None, fine[0], p.name
    x, y, w, h = fine[1]
    return ((x, y), (x + w, y + h)), fine[0], p.name



def _frame_door_box(fast: bool = False):
    """从**当前帧**取门框：**整门模板优先**，眼睛法兜底。

    ``fast=True``：**只用五档整门模板**（≈0.9s），跳过眼睛法(1.5s)与眼睛锚点(≈4s)。
    2026-11-30 实测：`_frame_door_box()` 全链 **6.6 秒**/次（模板 0.9 + 眼睛 1.5 + 锚点 4.2），
    而 SEARCH 每步都调它 ⇒ 80 步 = 8.8 分钟（r113 实测 20 步 3 分钟）。
    SEARCH 是"远处扫一圈找门"，模板（五档覆盖远/中远/中/中近/贴门）足够 ⇒ 用 fast。

    2026-11-29 19:3x（作者要求"多几个素材更稳"）：五档手工模板覆盖 远/中远/中/中近/贴门，
    模板命中即直接用它的框（边界天然一致，不会随距离漂移）；都没命中才退回眼睛法。
    """
    frame = _frame_grab()
    if frame is None:
        return None
    box, sc, name = _find_door_by_templates(bgr=frame)
    if box is not None:
        log.debug("门：整门模板命中 %s（分 %.3f）", name, sc)
        return box
    if fast:
        return None                      # fast：不跑眼睛法/眼睛锚点（那 5.7 秒留给别处）
    return _find_door_by_eyes(bgr=frame)


#: 居中「过冲/翻转」状态落盘（作者 2026-12-13 裁决 A）
#: 单步调试每步是新进程 ⇒ 内存里的 prev_err/flips 全丢 ⇒ 振荡保护形同虚设，
#: 实测在 ±138px 之间来回甩（dx=0.024 期望移 138px，实际移 275px = 2 倍过冲）。
#: 落盘后：符号翻转且幅度没明显缩小 ⇒ 步长对半砍（scale 0.5→0.25→…，下限 0.05）。
_OVERSHOOT: dict = {}
_OVERSHOOT_LOADED = False


def _overshoot_state(reload: bool = False) -> dict:
    """读居中状态（首次从 runtime_state.json 载入，之后用内存）。"""
    global _OVERSHOOT_LOADED
    if reload or not _OVERSHOOT_LOADED:
        try:
            _OVERSHOOT.clear()
            _OVERSHOOT.update(_load_overshoot())
        except Exception:                    # noqa: BLE001
            pass
        _OVERSHOOT_LOADED = True
    return _OVERSHOOT


def _overshoot_put(key: str, prev_err: float | None, scale: float) -> None:
    """写一条并落盘（key = 区域键，跨进程共享）。"""
    _cs = _overshoot_state()
    _cs[str(key)] = {"prev_err": None if prev_err is None else float(prev_err),
                       "scale": float(scale)}
    try:
        _save_overshoot(_cs)
    except Exception as exc:                 # noqa: BLE001
        log.debug("保存居中状态失败：%s", exc)


def _rotate_feature_to_center(getter, tol_ratio: float | None = None, max_iters: int = 12,
                           iter_cap: int = 2,
                              settle: float = 0.06, label: str = "feature", box0=None,
                              adaptive: bool = False,
                              turn_reason: str = "event_area_enter",
                              turn_scope: str = "fine"):
    # ★ 作者裁定 C（2026-11-29 22:3x）：**一次检测 → 转一次 → 再检测一次**，
    #   不收敛就算了（该走就走 / 该重置就重置），不再做多轮收敛。
    max_iters = min(int(max_iters), int(iter_cap))
    """**角度闭环**：把某个画面特征转到屏幕中心（P3，BetterGI 的分级增益做法）。

    控制律（不用 PI 的两大项，改为"已知增益 + 分级比例 + 死区 + 超时"）：
        ① 增益来自**在线标定** `camera_calib`（counts/px，实测得出，不写死角度）；
        ② 分级比例 ratio：误差越大越接近 1，越小越保守（防超调）
             |err| > 0.50w → 1.00
             |err| > 0.20w → 0.90
             |err| > 0.05w → 0.75
             其它          → 0.55
        ③ 死区：|err| ≤ tol（默认 2% 屏宽 ≈ 38px @1920）即认为居中；
        ④ 超时：最多 40 轮；连续两次符号翻转（振荡）⇒ ratio 再乘 0.5；
        ⑤ 遮挡：连续 2 次检测不到 ⇒ 用上一轮估计值与已发 count 推算，仍无 ⇒ 交给调用方。

    参考：BetterGI `CameraRotateTask`（controlRatio 分级 + 50ms 节奏 + 最多 50 次 + 超时告警）；
    绝区零一条龙：用上一轮样本校准下一轮下发幅度。
    """
    from sr_od.app.div_uni.m7a_port.camera_calib import CameraGain

    gain_obj = _camera_gain()
    # ★ A7（2026-12-11）：**本进程首次**居中时现场实测一次增益，作为 CameraGain 首样本。
    #   由来：旧路径 measure_turn_gain（2026-11-09 作者问「为什么从门边擦过去」）——
    #   增益写死/不一致会让"以为对准其实偏着"。新路径原来只有经验值 5.0，靠 EMA 慢慢学，
    #   12-11 实测首次居中要 3 步（err 1103→402→80）。实测一次后第 1 步就准。
    #   开关：USE_GAIN_PROBE=0 关闭（回到纯 EMA）。
    if USE_GAIN_PROBE and getattr(gain_obj, "_probed", False) is False:
        try:
            from sr_od.app.div_uni.m7a_port.camera_probe import probe_gain

            def _gx():
                b = getter()
                return None if not b else float((b[0][0] + b[1][0]) / 2.0)

            def _mv(c):
                _mouse_move_rel(int(c))

            _g = probe_gain(_gx, _mv)
            gain_obj._probed = True          # 每进程只测一次
            if _g:
                # probe 返回 px/count；CameraGain 要 counts/px ⇒ 取倒数
                _counts_per_px = 1.0 / _g
                gain_obj.record(500 if 500 < 900 else 500, 500.0 / _counts_per_px)
                log.info("转向增益实测（A7）：%.3f px/count ⇒ %.3f counts/px", _g, _counts_per_px)
            else:
                log.info("转向增益实测失败（目标不可见/位移太小）⇒ 沿用当前增益 %.2f",
                         gain_obj.gain.get(1, 0.0))
        except Exception as _exc:                # noqa: BLE001
            log.debug("转向增益实测异常：%s", _exc)
            gain_obj._probed = True
    frame = _frame_grab()
    # ★ 2026-12-12：抓不到帧时**不再直接失败** —— width 只用于换算死区与单步上限，
    #   回落到参考宽度即可（实测：游戏窗口不在时，离线测试与部分恢复流程会走这里）。
    width = frame.shape[1] if frame is not None else REF_W
    center = width / 2.0
    # 死区：默认按 1920 基准的 CENTER_TOL_PX_1080 换算（@4K=60px）；调用方可用 tol_ratio 显式覆盖
    tol = max(24.0, (tol_ratio * width * 2.0) if tol_ratio is not None
                      else CENTER_TOL_PX_1080 * width / 1920.0)
    # ★ 2026-12-13（A）：从盘上恢复「上一轮偏差 + 步长缩放」——单步/逐进程也能收敛
    _st_key = _current_area_key() or (_stage_text() or "unknown")
    _cs_cur = _overshoot_state().get(_st_key) or {}
    prev_err = _cs_cur.get("prev_err")
    _dx_scale = float(_cs_cur.get("scale", 1.0) or 1.0)
    flips = 0
    miss = 0
    est_err = None
    counts_last = 0
    # ★ 2026-11-29 17:2x（r84 实测）：调用方**刚检测到**这扇门（宽 270px）却进来就"未收敛"，
    #   因为本函数从空缓存起步、检测又是 35% 命中率 ⇒ 第 0 轮就连丢 3 次直接放弃。
    #   ⇒ 用调用方给的初始框做种子（last_box / est_err 都初始化），第 0 轮就能动作。
    last_box = box0
    if box0 is not None:
        est_err = (box0[0][0] + box0[1][0]) / 2.0 - (frame.shape[1] / 2.0)
    for i in range(max_iters):
        box = None
        # ★ 2026-11-29 22:3x（作者裁定 C）：**不再每轮重试 8 帧**。
        #   那个 8 是 1080p 小图时代的补丁（当时单帧命中率 35%）；现在有五档整门模板
        #   + 眼睛法 27 档，6 张历史帧实测**一帧即中**。而 4K 下 `_frame_door_box()` 一次
        #   约 9 秒 ⇒ 8 次 = 72s，正是 r101/r103/r104「视角不动、几分钟没日志」的根因。
        for _try in range(1):            # 一轮只检测一次（作者：已经有识别门了）
            box = getter()
            if box is not None:
                break
            time.sleep(0.05)
        if box is None and last_box is not None:
            # 用上一帧的框 + 已发 count 的标定效果外推（相机只转了那么多）
            dx_est = -counts_last / max(1e-6, gain_obj.gain[_sign_of(counts_last)])
            x1, y1 = last_box[0]
            x2, y2 = last_box[1]
            box = ((int(x1 + dx_est), y1), (int(x2 + dx_est), y2))
            log.info("%s 居中逐轮[%d]：**目标丢失** ⇒ 按标定外推 dx=%+.0f（miss=%d）",
                     label, i, dx_est, miss)
        if box is None:
            miss += 1
            if miss >= 3:
                log.info("%s 居中：连续 %d 次丢失 ⇒ 放弃", label, miss)
                return False
            # 用"上一轮误差 + 已发 count 的实际效果"外推（count→px 由标定给出）
            if est_err is not None:
                est_err = est_err + (-counts_last) / max(1e-6, gain_obj.gain[_sign_of(counts_last)])
                if abs(est_err) <= tol:
                    log.info("%s 居中：丢失但按标定外推已居中（%.0fpx）⇒ 判定完成", label, est_err)
                    return True
            time.sleep(settle)
            continue
        miss = 0
        last_box = box
        cx = (box[0][0] + box[1][0]) / 2.0
        err = cx - center
        est_err = err
        if abs(err) <= tol:
            log.info("%s 居中完成：偏差 %.0fpx ≤ %.0fpx（第 %d 轮）", label, err, tol, i)
            _decide("rotate_center", label=label, iters=i, err=round(err, 1))
            return True
        if adaptive:
            # ★ 2026-11-30 实测：dx>0 ⇒ 镜头左转 ⇒ 特征右移；想让特征往左（err<0）就发 dx>0
            #   ⇒ dx = err * 标定（dx/px），一次到位；仍走唯一受控入口 _turn_ctx。
            global _TURN_DX_PER_PX, _TURN_DX_SAMPLES
            dx = _dx_for_want(-err)          # want = 960 - cx = -err
            if abs(dx) < 0.002:
                log.info("%s 居中完成：偏差 %.0fpx 已在死区（adaptive, 第 %d 轮）", label, err, i)
                return True
            log.info("%s 居中逐轮[%d]（adaptive）：err=%+.0fpx 框=(%d,%d)-(%d,%d) dx=%+.4f",
                     label, i, err, box[0][0], box[0][1], box[1][0], box[1][1], dx)
            from sr_od.app.div_uni.m7a_port import move_policy as _mp2
            _scope = getattr(_mp2, "TURN_" + str(turn_scope).upper(), _mp2.TURN_FINE)
            _turn_ctx(turn_reason, _scope if isinstance(_scope, str) else _scope, dx)
            time.sleep(max(settle, 0.55))
            if prev_err is not None and abs(err - prev_err) >= 25:
                est = abs(dx) / abs(err - prev_err)
                _old_cal = _TURN_DX_PER_PX
                _TURN_DX_PER_PX = 0.7 * _old_cal + 0.3 * est
                _TURN_DX_SAMPLES += 1
            prev_err = err
            continue

        frac = abs(err) / width
        ratio = 1.00 if frac > 0.50 else 0.90 if frac > 0.20 else 0.75 if frac > 0.05 else 0.55
        if prev_err is not None and err * prev_err < 0:
            flips += 1
            # ★ 2026-12-13（A 裁决）：**过冲**判定 = 符号翻转且幅度没明显缩小（≥60%）。
            #   那就说明这一转跨过头了 ⇒ 步长对半砍（0.5 → 0.25 → …，下限 0.05），
            #   并且**落盘**，让下一轮（可能是新进程）继续用砍后的步长。
            if abs(err) >= 0.6 * abs(prev_err):
                _dx_scale = max(0.05, _dx_scale * 0.5)
                log.info("%s 过冲（err %+.0f→%+.0f，跨过头）⇒ 步长缩放降到 %.2f",
                         label, prev_err, err, _dx_scale)
            ratio *= 0.5 * _dx_scale
            log.info("%s 振荡（第 %d 次翻转）⇒ 比例降到 %.2f", label, flips, ratio)
            if flips >= 4:
                log.info("%s 连续振荡 4 次 ⇒ 放弃", label)
                _overshoot_put(_st_key, err, _dx_scale)
                return False
        ratio *= _dx_scale
        # 用**上一轮实测效果**在线校准增益（绝区零一条龙：上一轮样本校准下一轮幅度）
        if prev_err is not None and counts_last != 0:
            dpx_actual = prev_err - err
            if abs(dpx_actual) >= 4:
                gain_obj.record(counts_last, dpx_actual)
        prev_err = err
        # ★ 2026-11-29 17:1x（r83 实测：门找到后一去居中就"连续丢失 ⇒ 放弃"）：
        #   标定增益在 4K 像素下偏大 ⇒ 一步就把门甩出画面。
        #   **硬性单步上限**：单步最多修正 1/4 屏宽、counts ≤ 500。
        #   宁可多迭代几轮，也不允许一步把目标甩出视野。
        # ★ 2026-12-10：这里必须是 **-err**（门要移动的方向），不是 err。
        #   传 err 会让门在左边时继续左移：-164 → -240 → -465 → -862，从不收敛。
        want_px = max(-0.25 * width, min(0.25 * width, -err * ratio))
        counts = int(round(gain_obj.counts_for_px(want_px)))
        counts = max(-500, min(500, counts))
        # ★ 2026-11-30（作者要求 A）：**逐轮日志** —— 第几轮 / 偏差 / 目标框 / 本次 counts
        log.info("%s 居中逐轮[%d]：err=%+.0fpx 框=(%d,%d)-(%d,%d) want_px=%+.0f counts=%+d",
                 label, i, err, box[0][0], box[0][1], box[1][0], box[1][1],
                 want_px, counts)
        if counts == 0:
            counts = -1 if want_px > 0 else 1
        counts_last = counts
        _mouse_move_rel(counts)
        time.sleep(settle)
        # ★ 2026-12-13（A）：每转一次就落盘「本轮偏差 + 当前步长缩放」，
        #   下一次调用（可能是新进程）据此判断是否过冲。
        _overshoot_put(_st_key, err, _dx_scale)
    # ★ 2026-12-10：最后一转之后**再测一次**（否则死区 60px 时永远报超时）。
    #   这不是「多轮收敛」——只是动作后的验证，仍按作者裁定 C 只转到此为止。
    try:
        _box_last = getter()
        if _box_last:
            _err_last = (_box_last[0][0] + _box_last[1][0]) / 2.0 - center
            if abs(_err_last) <= tol:
                log.info("%s 居中完成：偏差 %.0fpx ≤ %.0fpx（末轮复测）",
                         label, _err_last, tol)
                return True
    except Exception as _exc:                      # noqa: BLE001
        log.debug("%s 末轮复测失败：%s", label, _exc)
    log.warning("%s 居中超时（%d 轮）", label, max_iters)
    return False


def _sign_of(v: int) -> int:
    return 1 if v >= 0 else -1


def _mouse_move_rel(counts: int) -> None:
    """只发相对鼠标移动（不按键、不抢前台之外的动作）。"""
    _ensure_foreground()
    _rel_move(int(counts))

def _turn_to_door(box, max_steps: int = 14) -> bool:
    # ★ 2026-11-29 19:2x：**去掉 self**。它是模块级函数，但签名里还留着 self，
    #   调用方 `_turn_to_door(box)` 于是把 box 当成 self、box 参数缺失 ⇒ TypeError
    #   被 except 吞掉 ⇒ 每次居中都被记成"未收敛"（r90 实测：门就在正中却连报两次未收敛）。
    """把门转到画面中心（改用 P3 角度闭环：标定增益 + 分级比例 + 死区 + 超时）。"""
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    if not MP.turn_allowed("door_in_view_center", MP.TURN_FINE):
        log.info("转视角被策略拒绝：door_in_view_center/fine")
        return False
    return _rotate_feature_to_center(lambda: _frame_door_box(), box0=box,
                                     max_iters=max_steps * 3, label="门")


def _walk_into_door(self, before_stage: str, max_forward: float = 25.0) -> bool:
    """闭环走向随意门，看到 F 提示就连按 F 进门。

    不用原版 ``process_random_door``：它把 ``detect_random_door()`` 的**标准帧坐标**
    与 ``win_x + width//2``（**屏幕绝对中心**，我们窗口在 x=947）比较，
    永远认为"门在很左边"，横移到撞墙。

    2026-11-24 02:29 从 M7A 成功日志挖到的关键：**门是「按 F」进去的，不是走进去**
    （序列：YOLO door → 对齐 → `f.png` 1.00「检测到F交互图标」→ 释放 w → 连按 F ×5）。

    2026-11-24 上午改成**闭环**：
      * 每 0.4 秒重新检测门，按 bbox 中心与 960 的偏差短按 a/d 对齐（偏差大就多按一下）；
      * 对齐后短按 w 逼近（0.4~0.6 秒一段），不长时间盲走；
      * **只有 `f.png` 命中才按 F**（用 door.png 提前按没用，且按完门图标消失会被误判"门离开视野"）；
      * 门 bbox 很大（≈已经贴到门上）但仍没 F 提示 ⇒ 原地试按一次 F 兜底。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()

    def advanced() -> bool:
        k = _stage_key()
        return k is not None and key0 is not None and k != key0

    def f_prompt() -> bool:
        # ★ 2026-11-25 19:4x：原来只查旧模板 DOOR_F_TEMPLATE —— 它在本机 4K 归一化帧上只有
        #   0.888（阈值 0.9）⇒ 这里永远"看不到 F 提示"（长距扫场 20 秒从未命中就是这么来的）。
        #   改用 _f_prompt()（新旧模板取或，M1 回归 13/13 验证）。
        return _f_prompt()

    def door_icon() -> bool:
        return auto.find_element(DOOR_TEMPLATE, "image", 0.9, crop=DOOR_ICON_CROP) is not None

    def press_f_series(reason: str) -> bool:
        """**只按一次** F（低频；作者要求避免高频误操作），不生效则冷却 3 秒。"""
        auto.press_key_up("w")
        log.info("按 F 尝试进门（%s，单次）", reason)
        if _press_f_series(key0):
            return True
        log.info("按 F 未生效 ⇒ 冷却 3 秒")
        time.sleep(3.0)
        return advanced()

    deadline = time.monotonic() + max_forward
    big_box_tried = False
    while time.monotonic() < deadline:
        if advanced():
            log.info("阶段已推进：%r → %r", before_stage, _stage_text())
            return True
        if f_prompt():
            if press_f_series("检测到 F 交互图标"):
                return True
            continue

        box = _door_box(self)
        if not box:
            # ★ 2026-11-24 12:48 实机：追到门边时 YOLO 反而看不到门了（门占满画面/出画），
            #   而 F 提示通常滞后 1~2 秒才出现。原来只等 0.5 秒就放弃 ⇒ 白跑一次。
            #   现在最多等 3 秒，其间一旦看到 F 提示就按 F。
            for _ in range(6):
                if advanced():
                    log.info("走门中阶段已推进：%r → %r", before_stage, _stage_text())
                    return True
                if f_prompt():
                    if press_f_series("门贴身后出现 F 提示"):
                        return True
                time.sleep(0.5)
            if not _door_box(self):
                log.info("走门：门框已丢 ⇒ 改为连续前进 + 轮询 F")
                # latency-ok: 一次性收尾动作，不在高频采样循环里
                return _walk_until_f_or_stage(self, max_seconds=10.0)
            continue

        (x1, y1), (x2, y2) = box
        cx = (x1 + x2) // 2
        height = y2 - y1
        offset = cx - REF_CX
        if abs(offset) > 90:
            # ★ 横移在障碍前常原地不动 ⇒ 改成转镜头对准（符号自校准）
            _turn_to_door(box, max_steps=2)
            continue

        if height >= 170 and not big_box_tried and _door_icon():
            # 门很大 **且** 看到了门图标（避免假阳性误触）：兜底按一次 F
            big_box_tried = True
            if press_f_series("门已贴脸且见门图标"):
                return True
            continue

        # 对齐后前进：带疾跑 0.7 秒一段（门口 F 提示由上面的轮询捕捉）
        auto.press_key_down("w")
        auto.press_key_down("shift")
        time.sleep(0.7)
        auto.press_key_up("w")
        auto.press_key_up("shift")
        time.sleep(0.1)

    auto.press_key_up("w")
    if advanced():
        return True
    log.info("走门未推进阶段（当前 %r）", _stage_text())
    return False


# ===================== 随意门的「两只白眼」校验（2026-11-28 17:5x 实机）=====================
#: ★ 2026-11-28 20:4x：这是 **1080p 标定值**，在原生 4K 上要 ×2 ⇒ 一律过 S()
DOOR_EYES_MIN_W_1080 = 50

#: 眼球模板法开关（2026-11-28 21:x 起为 **主判据**）
EYE_TEMPLATE_ENABLE = True
#: ★ 2026-12-16（作者 D1）：**锚点兜底的峰阈值**（原来写死在 `_find_door_by_eye_anchor` 里）。
#:   半分辨率预扫最高分若连它的 85% 都不到 ⇒ 4K 全分辨率也够不着 ⇒ 不跑锚点（省 ~4.2s/无门帧）。
EYE_ANCHOR_MIN = 0.45
EYE_ANCHOR_PRESCAN_MIN = EYE_ANCHOR_MIN * 0.85
#: ★ 2026-12-30（B1）：锚点兜底的**配对分**下限 —— 原来只看单峰 0.45 ⇒ 0.490 的「粉圆地毯」也过；
#:   真锚点命中 0.688~0.768（pi_result / turn_move_only），误报 0.490 ⇒ 下限 0.55。
_EYE_ANCHOR_PAIR_MIN = 0.55
#: ★ 2026-12-30（B3）：锚点命中分低于此值时，还要 `_door_has_eyes`（几何眼）二次确认。
_EYE_ANCHOR_GEO_SCORE = 0.65


def _pink_door_box(bgr=None):
    """用**粉色本体**定位门（闭眼时眼睛判据不成立，只能靠颜色找门体）。

    与 `_find_door_by_eyes` 的分工：
      · 睁眼（可交互）⇒ 眼睛法（最准，且天然排除装饰物）；
      · 闭眼（未解锁）⇒ 只能靠粉色大色块找到"那扇门在哪"，用来判断"这区还有事件没做完"。
    """
    import cv2
    import numpy as np

    if bgr is None:
        bgr = _frame_grab()
    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = cv2.bitwise_or(cv2.inRange(hsv, (135, 60, 60), (179, 255, 255)),
                       cv2.inRange(hsv, (0, 60, 60), (12, 255, 255)))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in cnts:
        a = cv2.contourArea(c)
        if a < 0.004 * w * h:                 # 太小不算门
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < 0.02 * w or bh < 0.02 * h:
            continue
        if not (0.4 <= bw / max(1, bh) <= 2.5):   # 门近似竖矩形
            continue
        if y + bh > 0.92 * h:                 # 排除底部 HUD 条
            continue
        if best is None or a > best[0]:
            best = (a, x, y, bw, bh)
    if best is None:
        return None
    _a, x, y, bw, bh = best
    # ★★ 2026-12-13（作者裁决 A）：**粉色只作候选，必须模板校核**。
    #   事故：财富区把「招财猫招牌」当门（粉色块 382x632），盲走复查误报"门已睁眼"
    #   ⇒ 盲走计数被清零 ⇒ 12 步预算永远走不完。
    #   实测：真门模板分 0.611~0.803；招牌 0.326、事件页 0.384、宝箱 0.358。
    #   ⇒ 模板 <0.50 一律不算门（唯一实现：`_find_door_by_templates`）。
    try:
        _tb, _tsc, _tname = _find_door_by_templates(bgr=bgr, min_score=0.50)
    except Exception as exc:                       # noqa: BLE001
        log.debug("粉色候选的模板校核失败：%s", exc)
        _tb, _tsc, _tname = None, 0.0, ""
    if _tb is None:
        log.info("粉色候选 (%dx%d @%d,%d) 模板分 %.3f <0.50 ⇒ **不是门**（%s）",
                 bw, bh, x, y, _tsc, _tname or "-")
        return None
    return ((x, y), (x + bw, y + bh))


#: 4K 眼球模板（作者 2026-11-28 21:0x：「不同距离多拍几张门」⇒ 用模板代替脆弱的圆度判据）
EYE_TPL_4K = "./assets/m7a/images/du_4k/eye_4k.png"   # 与本文件其它模板一致：相对项目根
#: 门框 / 眼球直径 的实测比例（取自 06_top_4k：门 409x545，眼球 71.9px）
DOOR_W_PER_EYE = 4.752
DOOR_H_PER_EYE = 6.836
#: 眼球中心在门框内的相对高度（眼睛在上部）
EYE_Y_IN_DOOR = 0.457
#   ▲ 2026-11-29 18:2x 由**作者手工裁剪的整门模板**反推（网格搜索平均像素差 7.01）：
#     先在 4K 原帧上搜索缩放/偏移，使裁剪与作者模板像素差最小，再换算成这三个比值。
#     之前的值（5.69 / 7.58 / 0.30）是估的，平均差 45.66 —— 顶部漏门框、底部多带地面。
# ! EYE_Y 基准是**眼睛峰值中心**（实测 my_≈911），不是旧框中心（971）；
#   用 0.680 会让框整体高 60px（实测：顶部带进树冠、底部切掉门底）。
#: 眼球模板里"眼睛圆"占模板边长的比例（模板 108px 里眼睛 ~72px）
EYE_CIRCLE_IN_TPL = 0.667

#: 眼球直径（ed）的几何门槛（与下游配对同一个判据，**唯一来源**）。
#: ★ 2026-12-22（作者裁 A+C 的 A）：预扫必须只比「过得了下游 ed 门槛」的尺度 ——
#:   run54 0471_133858 / run52 0227_083105 都是 0.22 极小尺度（1/2 分辨率 0.707 / 0.684，
#:   来自别处白色小点）压过真眼的 1.692 尺度（0.613 / 0.645）⇒ 全分辨率只精扫 ±1 档
#:   （0.22/0.246/0.276，眼径 16~18px < 0.008*3840=30.7px）⇒ **真门整扇漏检** ⇒ 走位 8 步 ⇒ 强制重置。
#:   只过滤「在几何上不可能被下游接受」的尺度，阈值/判据一个都不改。
EYE_ED_RATIO_MIN = 0.008
EYE_ED_RATIO_MAX = 0.09


def _eye_ed_ok(ed: float, fw: int) -> bool:
    """眼球直径 ed 是否过得了下游几何门槛（模板法与锚点法共用这一处）。"""
    return EYE_ED_RATIO_MIN * fw <= ed <= EYE_ED_RATIO_MAX * fw


def _eye_scale_passes_ed_gate(base: float, fw: int, frame_rel: float, tpl_w: int) -> bool:
    """这个模板尺度在**全分辨率**下算出的 ed 过得了 `_eye_ed_ok` 吗（预扫尺度过滤用）。

    ed 公式与下游一致：`side = int(round(tpl_w * base * frame_rel)); ed = side * EYE_CIRCLE_IN_TPL`。
    """
    side = int(round(tpl_w * base * frame_rel))
    return _eye_ed_ok(side * EYE_CIRCLE_IN_TPL, fw)


_eye_tpl_cache = {}


def _load_eye_tpl(scale: float):
    """按尺度取眼球模板（灰度）。scale=1.0 即 4K 原生尺寸。"""
    import cv2

    key = round(scale, 3)
    if key in _eye_tpl_cache:
        return _eye_tpl_cache[key]
    tpl = cv2.imread(EYE_TPL_4K, cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return None
    if abs(scale - 1.0) > 1e-6:
        tpl = cv2.resize(tpl, None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    _eye_tpl_cache[key] = tpl
    return tpl


#: 文本块搜索高度（原 TEXT_BLOCK_ROWS 从未定义）
TEXT_BLOCK_ROWS_FALLBACK = 420


def _find_door_by_eye_anchor(bgr=None):
    """**眼睛锚定 + 相似变换 + 结构验证**找门（作者 2026-11-29 选的 B 方案）。

    动机：斜视角下两只眼分数不对称（实测 0.69 / 0.60），"必须同时过阈值"的配对会整扇漏掉。
    做法（线性代数 + 结构闸门）：
      ① 找出所有眼睛峰（阈值放宽到 0.45），取最强的一个当**锚点眼**；
      ② 以它为中心，按"另一只眼在距离 d、偏角 θ"做**相似变换假设**（d 取 1.2~2.6 倍眼径，
         θ 取 ±25°），只在预测位置附近的小窗口里重匹配 ⇒ 用几何先验把弱峰捞回来；
      ③ 得到双眼后算中点/间距 → 推出门框（沿用 DOOR_W_PER_EYE 等常量）；
      ④ **结构验证**：两只眼之间应有门的深色竖条（门缝）⇒ 在中缝竖条上采样，
         要求"暗像素（V<120）占比 ≥ 30%"，否则不算门（防止两只白点凑巧匹配）。
    返回 (box, score, ed) 或 (None, 0.0, 0.0)。
    """
    import math

    import cv2
    import numpy as np

    if bgr is None:
        bgr = _frame_grab()
    if bgr is None:
        return None, 0.0, 0.0
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    fh, fw = gray.shape[:2]
    frame_rel = fw / 3840.0
    from pathlib import Path as _P

    tpl_p = _P(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "du_4k" / "eye_4k.png"
    tpl = cv2.imread(str(tpl_p), cv2.IMREAD_GRAYSCALE) if tpl_p.is_file() else None
    if tpl is None:
        return None, 0.0, 0.0

    # ★ 2026-12-16（作者 D2'）：**半分辨率预扫**（和 `_find_eyes_by_template` 同一套）。
    #   兜底原来在 4K 上把 27 档全扫（实测 4.2s）；半分辨率 31ms/档 ⇒ 27 档 ≈0.84s，
    #   回 4K 只精扫最高档 ±1（3 档）⇒ ~1.3s。27 档粗扫照旧全扫（不漏档），阈值留 15% 余量。
    _hw, _hh = max(1, fw // 2), max(1, fh // 2)
    gray_half = cv2.resize(gray, (_hw, _hh), interpolation=cv2.INTER_AREA)
    _pre_best = 0.0
    _pre_scores: list[float] = []          # 每档的半分辨率最高分（与 EYE_SCALES 对齐）
    for _base in EYE_SCALES:
        _side = int(round(tpl.shape[1] * _base * frame_rel * 0.5))
        _mx = 0.0
        # ★ 2026-12-22（作者裁 A）：与主判据同一个「下游 ed 门槛」过滤（不过门槛的档位记 0.0，
        #   仍占位以保持 `_pre_scores` 与 EYE_SCALES 下标对齐）。
        if 8 <= _side < min(_hh, _hw) and _eye_scale_passes_ed_gate(_base, fw, frame_rel, tpl.shape[1]):
            _tt = cv2.resize(tpl, (_side, _side), interpolation=cv2.INTER_AREA)
            _mx = float(cv2.minMaxLoc(cv2.matchTemplate(gray_half, _tt, cv2.TM_CCOEFF_NORMED))[1])
        _pre_scores.append(_mx)
        if _mx > _pre_best:
            _pre_best = _mx
    if _pre_best < EYE_ANCHOR_MIN * 0.85:
        return None, 0.0, 0.0
    # ★ 候选档位不能只取「预扫第一名 ±1」：实测 turn_move_only 的预扫前三是 0.772(小档误峰)/0.759/
    #   **0.756(真正的门眼档 idx13)** ⇒ ±1 会把它漏掉、斜视角回归直接丢门。
    #   取「预扫分 ≥ max(0.45×0.85, 0.95×最高)」的档位（即几乎并列的档都精扫），最多 6 档。
    _cand_scales = [EYE_SCALES[i] for i, _s in sorted(enumerate(_pre_scores), key=lambda t: -t[1])
                    if _s >= max(EYE_ANCHOR_MIN * 0.85, _pre_best * 0.95)][:6]

    # ① 收集所有峰（按分数降序，带 side）
    peaks = []
    for base in _cand_scales:
        side = int(round(tpl.shape[1] * base * frame_rel))
        if side < 12 or side >= min(fh, fw):
            continue
        tt = cv2.resize(tpl, (side, side), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(gray, tt, cv2.TM_CCOEFF_NORMED)
        work = res.copy()
        for _ in range(3):
            _, mx, _, loc = cv2.minMaxLoc(work)
            if mx < EYE_ANCHOR_MIN:
                break
            peaks.append((float(mx), loc[0] + side / 2.0, loc[1] + side / 2.0, side))
            x0 = max(0, loc[0] - side // 2); x1 = min(work.shape[1], loc[0] + side // 2)
            y0 = max(0, loc[1] - side // 2); y1 = min(work.shape[0], loc[1] + side // 2)
            work[y0:y1, x0:x1] = -1.0
    if not peaks:
        return None, 0.0, 0.0
    peaks.sort(key=lambda p: -p[0])

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

    def _dark_ratio(x1b, y1b, x2b, y2b, eye1, eye2) -> float:
        """门缝（两眼中间那条深色竖条）的暗像素占比。"""
        mx_ = int((eye1[1] + eye2[1]) / 2.0)
        top = int(min(eye1[2], eye2[2]))
        half = max(3, int(eye1[3] * 0.12))
        y0 = max(0, top + int(eye1[3] * 0.35))
        y1 = min(fh - 1, y0 + int(eye1[3] * 1.4))
        strip = hsv[y0:y1, max(0, mx_ - half):min(fw, mx_ + half)]
        if strip.size == 0:
            return 0.0
        v = strip[:, :, 2]
        return float((v < 120).mean())

    # ② 以每个强峰为锚点，做相似变换假设找第二只眼
    best = (0.0, None, 0.0)
    for s1, x1, y1, side1 in peaks[:4]:
        ed = side1 * EYE_CIRCLE_IN_TPL
        for d_mul in (1.6, 1.2, 2.0, 2.4):
            d = d_mul * ed
            for deg in (-25, -15, -8, 0, 8, 15, 25):
                for sgn in (1, -1):
                    rad = math.radians(deg)
                    dx = sgn * d * math.cos(rad)
                    dy = d * math.sin(rad)
                    px, py = x1 + dx, y1 + dy
                    if not (0 <= px < fw and 0 <= py < fh):
                        continue
                    side2 = side1
                    half = max(6, int(side2 * 0.75))
                    rx0 = int(max(0, px - half)); rx1 = int(min(fw, px + half))
                    ry0 = int(max(0, py - half)); ry1 = int(min(fh, py + half))
                    if rx1 - rx0 < side2 or ry1 - ry0 < side2:
                        continue
                    sub = gray[ry0:ry1, rx0:rx1]
                    tt = cv2.resize(tpl, (side2, side2), interpolation=cv2.INTER_AREA)
                    res = cv2.matchTemplate(sub, tt, cv2.TM_CCOEFF_NORMED)
                    _, mx2, _, loc2 = cv2.minMaxLoc(res)
                    if mx2 < 0.45:
                        continue
                    e1 = (s1, x1, y1, side1)
                    e2 = (float(mx2), rx0 + loc2[0] + side2 / 2.0,
                          ry0 + loc2[1] + side2 / 2.0, side2)
                    pair_score = (s1 + mx2) / 2.0
                    if pair_score < _EYE_ANCHOR_PAIR_MIN:
                        continue
                    if pair_score <= best[0]:
                        continue
                    # 眼径合理性（与严格配对同一门槛）：ed=10px 这种必然是误报
                    if not _eye_ed_ok(ed, fw):
                        continue
                    gap = math.hypot(e1[1] - e2[1], e1[2] - e2[2])
                    if not (1.0 * ed <= gap <= 2.8 * ed):
                        continue
                    if abs(e1[2] - e2[2]) > 0.35 * ed:
                        continue
                    bw = DOOR_W_PER_EYE * ed
                    bh = DOOR_H_PER_EYE * ed
                    mx_ = (e1[1] + e2[1]) / 2.0
                    my_ = (e1[2] + e2[2]) / 2.0
                    x1b = int(max(0, mx_ - bw / 2.0)); x2b = int(min(fw - 1, mx_ + bw / 2.0))
                    y1b = int(max(0, my_ - EYE_Y_IN_DOOR * bh)); y2b = int(min(fh - 1, y1b + bh))
                    if x2b - x1b < 12 or y2b - y1b < 12:
                        continue
                    # ★ 2026-12-30（B2）：几何否决 —— 眼睛中点 / 框贴画面底部（脚下地毯/地面）⇒ 不是门
                    if my_ > 0.80 * fh or y2b > 0.95 * fh:
                        continue
                    # ④ 结构验证：门缝必须够暗
                    dr = _dark_ratio(x1b, y1b, x2b, y2b, e1, e2)
                    if dr < 0.18:
                        continue
                    best = (pair_score, ((x1b, y1b), (x2b, y2b)), ed)
    if best[1] is None:
        return None, 0.0, 0.0
    return best[1], best[2], best[0]


def _find_eyes_by_template(bgr=None, roi=None):
    """用**4K 眼球模板**找随意门（主判据，2026-11-28 21:x 起）。

    :param roi: 可选 `(x1, y1, x2, y2)`（**全帧像素**坐标）—— 只在这次扫（优化 #1-C，2026-12-23）：
        上一步刚见过睁眼门时由 `_door_roi_hint()` 给出保守窗口；尺度标定/门宽闸门仍按**全帧宽**算，
        返回框仍是全帧坐标。ROI 没命中 ⇒ 调用方 `_find_door_by_eyes` 立刻回退整帧重扫（结果不降级）。

    为什么换模板法
    --------------
    作者的原话：「那你在不同距离多拍几张🚪的照片不就行了」。
    几何法（白块圆度 + 配对）在 4K 上会把**眼睛和门框/金色描边/点阵装饰连成一片**，
    圆度必然掉到 0.3 以下 ⇒ 永远检不到；而模板法只看"眼球这个图案"，
    不受粘连影响，也不怕缩放（多尺度）。

    实现
    ----
    * 模板：``assets/m7a/images/du_4k/eye_4k.png``（108×108，从 06_top 帧切）；
    * 尺度：基准 0.30~1.0 × （帧宽 / 3840）—— **帧相对**，1080 归一化帧也走同一套；
    * 配对：两点水平成对（y 差 ≤ 0.30d、间距 1.0~2.6d），取**平均分最高**的一对；
    * 外扩：门宽 = 5.69×眼径、门高 = 7.58×眼径、眼睛在门上部 30%（全部实测标定）；
    * 闸门：门宽 ≤ 60% 帧宽（挡掉"整扇门/墙被当成眼球"的误检）。

    返回 ``(box, eye_diameter, score)``；box 为 ``((x1, y1), (x2, y2))``。
    """
    import cv2
    import numpy as np
    from pathlib import Path

    if bgr is None:
        try:
            bgr = _frame_grab()
        except Exception:                    # noqa: BLE001
            bgr = None
    if bgr is None:
        return None, 0.0, 0.0

    tpl_path = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "du_4k" / "eye_4k.png"
    tpl = cv2.imread(str(tpl_path), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return None, 0.0, 0.0

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    fh, fw = gray.shape[:2]
    frame_rel = fw / 3840.0                  # 4K = 1.0，1920 归一化 = 0.5

    # ★ 2026-12-23（优化 #1-C）：给了 roi 就只在这块里做模板匹配（坐标仍按全帧、尺度仍按全帧宽）。
    _ox, _oy = 0, 0
    if roi is not None:
        try:
            _rx1, _ry1, _rx2, _ry2 = (int(v) for v in roi)
            _rx1, _ry1 = max(0, _rx1), max(0, _ry1)
            _rx2, _ry2 = min(fw, _rx2), min(fh, _ry2)
            if _rx2 - _rx1 >= 16 and _ry2 - _ry1 >= 16:
                gray = gray[_ry1:_ry2, _rx1:_rx2]
                _ox, _oy = _rx1, _ry1
        except Exception:                    # noqa: BLE001
            _ox, _oy = 0, 0
    gh, gw = gray.shape[:2]

    best = (0.0, None, 0.0)                  # (score, box, eye_d)

    # ★★★ 2026-11-29 22:4x（作者裁定 A1）：**半分辨率预扫**。
    #   实测 4K 全幅单次 matchTemplate 138ms ⇒ 27 档 = 3.7s；
    #   1/2 分辨率单次 31ms ⇒ 27 档 = 0.84s。
    #   所以：先在 1/2 图上把 27 档全扫一遍（不漏档位！之前"只挑7档"才导致近门漏检），
    #   拿到最高分档位后，再回 4K 只对 ±1 档做精细匹配（3×138ms）。
    #   总耗时 ≈ 0.84 + 0.42 ≈ 1.3s（原来 4.1s），召回保持（档位没被跳过）。
    _half_w, _half_h = max(1, gw // 2), max(1, gh // 2)
    gray_half = cv2.resize(gray, (_half_w, _half_h), interpolation=cv2.INTER_AREA)
    _prescan = (0.0, 0)                      # (score, scale_index)
    for _idx, _base in enumerate(EYE_SCALES):
        # ★ 2026-12-22（作者裁 A）：只比「下游 ed 门槛过得去」的尺度（否则 0.22 小尺度高分
        #   会把真眼尺度挤出 ±1 精扫窗口；见 EYE_ED_RATIO_MIN 注释与 run54 0471_133858）。
        if not _eye_scale_passes_ed_gate(_base, fw, frame_rel, tpl.shape[1]):
            continue
        _side = int(round(tpl.shape[1] * _base * frame_rel * 0.5))
        if _side < 8 or _side >= min(_half_h, _half_w):
            continue
        _tt = cv2.resize(tpl, (_side, _side), interpolation=cv2.INTER_AREA)
        _, _mx, _, _ = cv2.minMaxLoc(cv2.matchTemplate(gray_half, _tt, cv2.TM_CCOEFF_NORMED))
        if _mx > _prescan[0]:
            _prescan = (float(_mx), _idx)
    if _prescan[0] < EYE_NCC_MIN * 0.85:     # 半分辨率分会略低，留 15% 余量
        return None, 0.0, _prescan[0]
    _cand_scales = [EYE_SCALES[i] for i in
                    range(max(0, _prescan[1] - 1), min(len(EYE_SCALES), _prescan[1] + 2))
                    if _eye_scale_passes_ed_gate(EYE_SCALES[i], fw, frame_rel, tpl.shape[1])]
    for base in _cand_scales:
        k = base * frame_rel
        side = int(round(tpl.shape[1] * k))
        if side < 12 or side >= min(gh, gw):
            continue
        tt = cv2.resize(tpl, (side, side), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(gray, tt, cv2.TM_CCOEFF_NORMED)
        peaks = []
        work = res.copy()
        for _ in range(6):
            _, mx, _, loc = cv2.minMaxLoc(work)
            if mx < EYE_NCC_MIN:
                break
            peaks.append((mx, loc[0] + side / 2.0 + _ox, loc[1] + side / 2.0 + _oy))
            x0 = max(0, loc[0] - side // 2)
            y0 = max(0, loc[1] - side // 2)
            work[y0:y0 + side, x0:x0 + side] = -1.0
        peaks.sort(key=lambda t: -t[0])
        for i in range(len(peaks)):
            for j in range(i + 1, len(peaks)):
                s1, x1, y1 = peaks[i]
                s2, x2, y2 = peaks[j]
                sc = (s1 + s2) / 2.0
                if sc < EYE_NCC_MIN or sc <= best[0]:   # 配对平均分阈值（已随 EYE_NCC_MIN 下调）
                    continue
                ed = side * EYE_CIRCLE_IN_TPL
                if not _eye_ed_ok(ed, fw):
                    continue
                if abs(y1 - y2) > 0.30 * ed:
                    continue
                gap = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
                if not (1.0 * ed <= gap <= 2.6 * ed):
                    continue
                bw = DOOR_W_PER_EYE * ed
                bh = DOOR_H_PER_EYE * ed
                if bw > 0.60 * fw:
                    continue
                mx_, my_ = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                x1b = int(max(0, mx_ - bw / 2.0))
                x2b = int(min(fw - 1, mx_ + bw / 2.0))
                y1b = int(max(0, my_ - EYE_Y_IN_DOOR * bh))
                y2b = int(min(fh - 1, y1b + bh))
                if x2b - x1b < 12 or y2b - y1b < 12:
                    continue
                best = (sc, ((x1b, y1b), (x2b, y2b)), ed)
    if best[1] is None:
        # ★ 2026-12-16（D1）：配对失败也把**预扫最高分**带出去（`_find_door_by_eyes` 据此决定要不要跑锚点）
        return None, 0.0, _prescan[0]
    return best[1], best[2], best[0]


#: 门状态记忆（滞回）。单步会话/正式流程共用一份即可（作者 2026-12-01 拍板）。
_DOOR_MEM = None


def _door_mem():
    """懒加载门状态记忆（避免 import 期副作用）。"""
    global _DOOR_MEM
    if _DOOR_MEM is None:
        from sr_od.app.div_uni.m7a_port import door_state as _DS
        _DOOR_MEM = _DS.DoorStateMemory()
    return _DOOR_MEM


def _door_occluded(box, bgr=None) -> bool:
    """门框**下半部分**是否被"非门色"像素大量占据（= 可能被人/角色挡住）。

    为什么需要（作者 2026-12-01 确认「加遮挡检测」）：
        门被长时间挡住时，眼睛看不见 ⇒ 旧逻辑一路判 closed ⇒ 走错分支（去找交互/重置）。
        这里只看**下半部分**（眼睛在门框上 60%，下半被挡不影响眼睛本身，但说明有人站在门前）。

    :return: True = 可能被挡（此时应判 unknown，不要判 closed）
    """
    from sr_od.app.div_uni.m7a_port import door_state as _DS

    if box is None or bgr is None:
        return False
    import cv2
    import numpy as _np

    h_img, w_img = bgr.shape[:2]
    x1, y1 = max(0, int(box[0][0])), max(0, int(box[0][1]))
    x2, y2 = min(w_img, int(box[1][0])), min(h_img, int(box[1][1]))
    if x2 - x1 < 20 or y2 - y1 < 20:
        return False
    H = y2 - y1
    lower = bgr[y1 + int(H * 0.60):y2, x1:x2]
    if lower.size == 0:
        return False
    hsv = cv2.cvtColor(lower, cv2.COLOR_BGR2HSV)
    # "门色" = 粉色/紫色系（H 在品红-紫区间）或很暗（门缝）
    door_color = cv2.inRange(hsv, _np.array([125, 40, 30]), _np.array([178, 255, 255]))
    dark = cv2.inRange(hsv, _np.array([0, 0, 0]), _np.array([180, 255, 90]))
    is_door = cv2.bitwise_or(door_color, dark)
    other_ratio = 1.0 - (float((is_door > 0).sum()) / float(is_door.size))
    return other_ratio >= _DS.OCCLUDE_MIN_RATIO


def _door_state_stable(frame, *, kind: str = "", stage: str = "",
                       prompt_whitelist: bool = False, roi=None):
    """带记忆的**门状态**判定（作者 2026-12-01 拍板的滞回方案）。

    :return: ``(state, box, rule)``；state ∈ {open, closed, unknown}
    """
    try:
        raw_state, box = _door_lock_state(bgr=frame, roi=roi)
    except Exception:                        # noqa: BLE001
        raw_state, box = None, None
    has_eyes = (raw_state == "open")
    occluded = _door_occluded(box, frame) if box is not None else False
    state, rule = _door_mem().observe(
        has_eyes=has_eyes, door_body=(box is not None), occluded=occluded,
        box=box, kind=kind, stage=stage, prompt_whitelist=prompt_whitelist)
    return state, box, rule


#: ★ 2026-12-22（作者裁 A+C 的 C；run51/52/54「刚见过门」兜底）：
#:   最近一次「flow 门态=open」的流程序号（`_FLOW_SEQ`）与区域键。
#:   防「漏检一帧 ⇒ 门态 unknown ⇒ `_battle_step` 盲走 3s / 盲走分支 0.5s ⇒ 离门远去 ⇒ 8 步 ⇒ 强制重置」。
#:   只在 `_DOOR_SEEN_OPEN_HOLD` 步内生效（**预算写死，防死循环**：超了照旧走盲走/找门链）。
_DOOR_SEEN_OPEN: dict = {}
_DOOR_SEEN_OPEN_HOLD = 2


def _mark_door_seen_open(stage_text: str | None = None, box=None) -> None:
    """记下「刚见过睁眼门」（flow 算出 门态=open 时调）。只记流程序号与区域键。

    :param stage_text: flow 本步已读到的阶段行文本（`_flow_step_once_raw(stage_text=...)` 传下来）
        → 区域键复用 `_current_area_key(stage_text)`，不再单独 OCR；None ⇒ 照旧现读。
    """
    try:
        area = _current_area_key(stage_text) or ""
    except Exception:                      # noqa: BLE001
        area = ""
    _DOOR_SEEN_OPEN["seq"] = _FLOW_SEQ
    _DOOR_SEEN_OPEN["area"] = area
    _DOOR_SEEN_OPEN["box"] = box          # 优化 #1-C：下一步的保守 ROI 提示（`_door_roi_hint`）


def _door_seen_recently(stage_text: str | None = None) -> bool:
    """刚见过睁眼门（≤ `_DOOR_SEEN_OPEN_HOLD` 步、同一区域）⇒ True：**不盲走**，原地重判门态。

    :param stage_text: 传给 `_current_area_key(stage_text)` 复用本步阶段行（None ⇒ 照旧现读）。

    用途唯一：漏检兜底（作者 2026-12-22 裁 C）。超过预算或换了区域 ⇒ False（恢复原行为）。
    """
    seq = _DOOR_SEEN_OPEN.get("seq")
    if seq is None or _FLOW_SEQ <= 0:
        return False
    age = _FLOW_SEQ - int(seq)
    if age < 0 or age > _DOOR_SEEN_OPEN_HOLD:
        return False
    area0 = _DOOR_SEEN_OPEN.get("area") or ""
    try:
        area1 = _current_area_key(stage_text) or ""
    except Exception:                      # noqa: BLE001
        area1 = ""
    if area0 and area1 and area0 != area1:
        return False
    return True


# ---- 优化 #1-C（2026-12-23）：门搜索 ROI（保守）-----------------------------------------------
#: ROI 命中/回退统计（只记）
_DOOR_ROI_STATS = {"hit": 0, "miss": 0}

#: ROI 最小窗口（保守；作者 2026-12-23：「一开始先保守一点，我担心 ROI 太小学别不到」）
DOOR_ROI_MIN_W_RATIO = 0.60
DOOR_ROI_MIN_H_RATIO = 0.70


def _note_door_roi(hit: bool) -> None:
    """记一次 ROI 结果；未命中回退时打日志（前 5 次 + 每 20 次），便于看窗口够不够大。"""
    try:
        _DOOR_ROI_STATS["hit" if hit else "miss"] += 1
        if not hit:
            _n = _DOOR_ROI_STATS["miss"]
            if _n <= 5 or _n % 20 == 0:
                log.info("门 ROI 未命中 ⇒ 回退整帧重扫（累计 miss=%d hit=%d）",
                         _n, _DOOR_ROI_STATS["hit"])
    except Exception:                        # noqa: BLE001
        pass


def _door_roi_from_box(box, fw: int, fh: int):
    """上次睁眼门框 → 保守 ROI（全帧像素 `(x1,y1,x2,y2)`）；算不出就 None。

    保守口径：框外各扩 max(15% 帧宽, 0.5×框宽) / max(15% 帧高, 0.4×框高)；
    且窗口不小于 60% 帧宽 × 70% 帧高（围绕框中心扩）。
    """
    try:
        (x1, y1), (x2, y2) = box
        bw, bh = float(x2 - x1), float(y2 - y1)
        if bw <= 0 or bh <= 0:
            return None
        mx = max(0.15 * fw, 0.5 * bw)
        my = max(0.15 * fh, 0.4 * bh)
        cx, cy = (float(x1) + float(x2)) / 2.0, (float(y1) + float(y2)) / 2.0
        rx1, ry1, rx2, ry2 = x1 - mx, y1 - my, x2 + mx, y2 + my
        min_w, min_h = DOOR_ROI_MIN_W_RATIO * fw, DOOR_ROI_MIN_H_RATIO * fh
        if rx2 - rx1 < min_w:
            rx1, rx2 = cx - min_w / 2.0, cx + min_w / 2.0
        if ry2 - ry1 < min_h:
            ry1, ry2 = cy - min_h / 2.0, cy + min_h / 2.0
        rx1, ry1 = max(0, int(rx1)), max(0, int(ry1))
        rx2, ry2 = min(int(fw), int(round(rx2))), min(int(fh), int(round(ry2)))
        if rx2 - rx1 < 16 or ry2 - ry1 < 16:
            return None
        return (rx1, ry1, rx2, ry2)
    except Exception:                        # noqa: BLE001
        return None


def _door_roi_hint(stage_text: str | None = None):
    """本步找门用的**保守 ROI**（全帧像素）；拿不准 ⇒ None（=整帧，行为同旧）。

    条件（与「刚见过睁眼门」同一预算）：最近一步（≤ `_DOOR_SEEN_OPEN_HOLD` 步、同区域）门态=open
    且记过门框。区域用 `_current_area_key(stage_text)` 复用本步阶段行（不再 OCR）。
    """
    try:
        seq = _DOOR_SEEN_OPEN.get("seq")
        box = _DOOR_SEEN_OPEN.get("box")
        if seq is None or box is None or _FLOW_SEQ <= 0:
            return None
        age = _FLOW_SEQ - int(seq)
        if age < 0 or age > _DOOR_SEEN_OPEN_HOLD:
            return None
        area0 = _DOOR_SEEN_OPEN.get("area") or ""
        area1 = _current_area_key(stage_text) or ""
        if area0 and area1 and area0 != area1:
            return None
        frame = _frame_grab()
        if frame is None:
            return None
        fh, fw = frame.shape[:2]
        return _door_roi_from_box(box, fw, fh)
    except Exception:                        # noqa: BLE001
        return None


def _should_check_enemy(stage_text: str | None = None) -> bool:
    """主循环 refresh 里「要不要跑 `_see_enemy()`（模板 + 两级 ROI OCR ≈1.3 s/次）」的闸门。

    ★ 2026-12-23（优化 #1-D，作者确认）：既有规则**「门已睁眼 ⇒ 本区已清完」**（`_battle_step` 同款）
      ⇒ 刚见过睁眼门（≤ `_DOOR_SEEN_OPEN_HOLD` 步、同区域）的走门步里本区没有怪，`obs.enemy` 必为 False；
      没必要每步花 ~1.08 s 做两级 OCR 去确认「没有名牌」。其余步骤一律照旧查（返回 True）。
      `stage_text` 传本步已读的阶段行 → `_current_area_key(stage_text)` 不再 OCR。
    """
    try:
        if _door_seen_recently(stage_text):
            return False
    except Exception:                        # noqa: BLE001
        pass
    return True


def _door_prompt_open(bgr) -> bool:
    """提示带里是否读到「随意门」—— 门的**第三条判据**（近/斜角：眼睛模板与粉体模板都失手）。

    ★ 2026-12-21（作者裁 A，run51）：近/斜角门 `_find_door_by_eyes` None、`_pink_door_box` 模板分
      0.393/0.486 < 0.50；而 `_ocr_crop_rows(bgr, PROMPT_BAND_CROP)` 与 flow 的 F 提示读取同源。
      复用既有实现（`_ocr_crop_rows` + `_is_random_door_label`），不另造。
    """
    try:
        rows = _ocr_crop_rows(bgr, PROMPT_BAND_CROP)
    except Exception:                      # noqa: BLE001
        return False
    for row in rows or []:
        t = row[0] if row else ""
        if t and _is_random_door_label(str(t)):
            return True
    return False


def _door_lock_state(bgr=None, box=None, roi=None):
    """判断随意门是**睁眼（可交互）**还是**闭眼（未解锁）**，返回 ``(state, box)``。

    ★ 2026-11-28 20:3x（作者手动验证）：「门闭眼是因为没交互完事件」。
      也就是说 **闭眼 = 本区还有事件没做完**，是一条可直接用的闭环信号：
      看到闭眼门 ⇒ 不要去贴它，先去找没做完的事件。

    判据：
      · ``open``  ：框内有成对的**亮白圆块 + 黑瞳**（复用 `_door_has_eyes` 的几何）；
      · ``closed``：框内**没有**白眼球，但有 ≥2 个**深色圆块**（黑圈 + 横线）水平成对；
      · ``None``  ：框内既不是睁眼也不像闭眼（可能只是粉色招牌）。
    """
    import cv2
    import numpy as np

    if bgr is None:
        bgr = _frame_grab()
    if bgr is None:
        return None, None
    # ★ 2026-12-01（作者拍板 A 的正确形态）：**模板法命中眼睛 ⇒ 直接判 open**。
    #   依据（证据帧 debug/frames/20261201/0001_174815.jpg）：
    #     模板法能稳定找到门框（眼睛在），但"数白圆块"的几何法会被遮挡打败 ——
    #     左眼被阮・梅的头压掉一角后只剩一段弧，面积 1272（≥ 新下限 939）但**圆度 0.13** ⇒ 筛掉 ⇒ 只数到 1 只。
    #   认识：**几何法只是二次验证，不该否决"看见眼睛"这个强证据**（模板匹配本身就是拿眼睛当模板）。
    _by_eyes = None
    try:
        _by_eyes = _find_door_by_eyes(bgr=bgr, roi=roi)
    except Exception:                        # noqa: BLE001
        _by_eyes = None
    if _by_eyes is not None:
        # ★ 2026-12-30（B2，实机 08:36:56）：**几何否决** —— 眼睛中点 y > 0.80H 或框底 y2 > 0.95H
        #   ⇒ 框在画面底部（脚下粉色圆垫/地面），不是门；丢掉后落到下面的闭眼/粉体/提示带判据。
        _h_b = bgr.shape[0] if bgr is not None else 0
        if _h_b:
            _cy_b = (_by_eyes[0][1] + _by_eyes[1][1]) / 2.0
            if _cy_b > 0.80 * _h_b or _by_eyes[1][1] > 0.95 * _h_b:
                log.info("门框几何否决：%r 中心 y=%.2f、底 y=%.2f（贴底）⇒ 不当门",
                         _by_eyes, _cy_b / _h_b, _by_eyes[1][1] / _h_b)
                _by_eyes = None
        if _by_eyes is not None:
            return "open", _by_eyes
    # ★ 2026-12-16（作者：做 A）：**删掉对 _find_door_by_eyes 的第二次调用**。
    #   上面 `_by_eyes` 已经是 None（非 None 早已 return open）—— 同一帧、同一函数、同一个结果，
    #   原来这一调在**无门帧**要白花 5.7s（实测 `_door_lock_state` 11~12s vs 有门 1.5s）。
    if box is None:
        # 闭眼门过不了眼睛判据 ⇒ 用粉色本体定位（只为判断"门在哪/锁没锁"）
        try:
            box = _pink_door_box(bgr=bgr)
        except Exception:                    # noqa: BLE001
            box = None
    if box is None:
        # ★ 2026-12-21（作者裁 A）：近/斜角门 —— 眼睛模板与粉体框都失手（run51 0770/0888：
        #   模板分 0.393/0.486 <0.50），但提示带读得到「随意门」⇒ 仍判 open（box=None，
        #   交给 flow「open 无框」分支：能读到提示就按 F，读不到就原地不动）。
        if _door_prompt_open(bgr):
            return "open", None
        return None, None

    if _door_has_eyes(box, bgr=bgr):
        return "open", box
    h_img, w_img = bgr.shape[:2]
    x1, y1 = max(0, int(box[0][0])), max(0, int(box[0][1]))
    x2, y2 = min(w_img, int(box[1][0])), min(h_img, int(box[1][1]))
    crop = bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return None, box
    H, W = crop.shape[:2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    # 深色圆块（闭眼的黑圈）：V 低
    dark = cv2.inRange(hsv, (0, 0, 0), (180, 255, 90))
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    cnts, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    circles = []
    for c in cnts:
        a = cv2.contourArea(c)
        (cx, cy), r = cv2.minEnclosingCircle(c)
        d = 2 * r
        if not (0.08 * W <= d <= 0.40 * W):
            continue
        peri = cv2.arcLength(c, True)
        circ = 4 * np.pi * a / (peri ** 2) if peri > 0 else 0
        if circ < 0.55:
            continue
        circles.append((cx, cy, d))
    if len(circles) >= 2:
        circles.sort(key=lambda t: (t[1], t[0]))
        for i in range(len(circles) - 1):
            a, b = circles[i], circles[i + 1]
            dm = (a[2] + b[2]) / 2
            if abs(a[1] - b[1]) <= 0.25 * H and 0.8 * dm <= abs(a[0] - b[0]) <= 3.0 * dm:
                return "closed", box
    # ★ 2026-12-18（近距闭眼门，run39 20:45~20:48 门 1361x1685）：几何闭眼判据被人挡住 ——
    #   角色贴在门前，右眼的黑圈跟头发连成一片 ⇒ 圆度 0.23 < 0.55 ⇒ 只数到 1 个圆 ⇒ None。
    #   ⇒ 用闭眼**模板名**当证据（放最后：中距闭眼走几何、不花这次模板；近了才多花）。
    try:
        _tb, _tsc, _tn = _find_door_by_templates(bgr=bgr)
        if _tb is not None and "closed" in (_tn or ""):
            return "closed", box
    except Exception:                        # noqa: BLE001
        pass
    return None, box


def _find_door_by_eyes(bgr=None, min_d: int = 0, max_d: int = 0, roi=None):
    """**直接用「两只白眼」在整帧里找随意门**，返回门框 ``((x1,y1),(x2,y2))`` 或 None。

    为什么改成"从眼睛找门"
    ----------------------
    17:5x 实机 / 录像标定两头都被打脸：
      · 颜色法给的框**只圈到门的一小块**（62×132，把眼睛切掉）⇒ 颜色不可靠；
      · 粉色售货机与门同色同形（75×88，宽高比 1.17）⇒ 颜色法必然误检。
    而"两只白眼 + 黑瞳"是随意门独一无二的标志（售货机没有、招牌没有）。
    所以主判据应该**是眼睛**，不是粉色。

    做法（整帧，缩到 1/2 计算，速度快）：
      1. 高亮白（V≥200, S≤60）连通块，要求圆度 ≥0.45、直径在 [min_d, max_d]；
      2. 两两配对：直径比 0.6~1.7、中心 y 差 ≤0.35×平均直径、水平间距 ≤3.5×平均直径；
      3. 每个白块中心附近要有暗像素（瞳孔）；
      4. 取间距最合理的一对，外扩成门框（眼框左右各扩 0.6 宽、上下扩 0.9/1.4 高）。
    """
    import cv2
    import numpy as np

    if bgr is None:
        try:
            bgr = _frame_grab()
        except Exception:                    # noqa: BLE001
            bgr = None
    # ★ 2026-11-28 21:x：**模板法优先**（作者："多拍几张不就行了"）。
    #   实测 4K 6/6 全命中、框宽与门宽一致；几何法在 4K 上会把眼睛和门框连成一片而失效，
    #   所以先试模板，失败才落到下面的几何判据（保留以兼容 1080p 与异常画面）。
    if EYE_TEMPLATE_ENABLE and bgr is not None:
        try:
            _tb, _td, _ts = _find_eyes_by_template(bgr=bgr, roi=roi)
            if _tb is not None:
                if roi is not None:
                    _note_door_roi(True)
                return _tb
            if roi is not None:
                # ★ 2026-12-23（优化 #1-C，保守）：ROI 没命中 ⇒ 立刻回退整帧重扫（结果不降级）
                _tb, _td, _ts = _find_eyes_by_template(bgr=bgr)
                if _tb is not None:
                    _note_door_roi(False)
                    return _tb
            # ★ 2026-12-16（作者 D1）：**预扫最高分不够就不跑锚点兜底**（级联/coarse-to-fine）。
            #   锚点自己放宽到 EYE_ANCHOR_MIN=0.45 才收峰；半分辨率预扫留 15% 余量都够不着它的 85%
            #   ⇒ 4K 全分辨率也够不着 ⇒ 白扫 27 档（实测 4.2~4.6s/无门帧，作者 17:57 定 D1）。
            if _ts < EYE_ANCHOR_PRESCAN_MIN:
                log.debug("门：预扫最高分 %.3f < %.3f ⇒ 跳过锚点兜底", _ts, EYE_ANCHOR_PRESCAN_MIN)
            else:
                # 2026-11-29 15:5x（作者选的 B 方案）：严格配对失败 ⇒ 锚点眼+相似变换+门缝验证再捞一次
                _ab, _ad, _as = _find_door_by_eye_anchor(bgr=bgr)
                if _ab is not None:
                    _geo_ok = True
                    if _as < _EYE_ANCHOR_GEO_SCORE:
                        # ★ 2026-12-30（B3）：低分锚点命中要几何眼二次确认（防把地毯/地面当门）
                        try:
                            _geo_ok = bool(_door_has_eyes(_ab, bgr=bgr))
                        except Exception:            # noqa: BLE001
                            _geo_ok = False
                    if not _geo_ok:
                        log.info("门：锚点命中分 %.3f < %.2f 且几何眼不成立 ⇒ 不认", _as, _EYE_ANCHOR_GEO_SCORE)
                    else:
                        log.info("门：严格配对未过 ⇒ 锚点眼+相似变换命中（分 %.3f, ed=%.1f）", _as, _ad)
                        _decide("door_eye_anchor", score=round(_as, 3), ed=round(_ad, 1))
                        return _ab
        except Exception as exc:                    # noqa: BLE001
            log.debug('_find_door_by_eyes 忽略异常', exc)

    # 1080p 标定的眼睛直径范围 [16, 260] ⇒ 按**这一帧**的尺度换算
    if not min_d:
        min_d = _px(bgr, 16)
    if not max_d:
        max_d = _px(bgr, 260)
    if bgr is None:
        try:
            bgr = _frame_grab()
        except Exception:                    # noqa: BLE001
            return None
    if bgr is None:
        return None

    # ★ 2026-11-28 20:6x：原来是**硬编码 0.5** —— 4K 帧刚好缩到 1920（对），
    #   但 1080 帧会被再缩一半 ⇒ 远处门上的小眼睛（8~12px）直接消失。
    #   改成按帧宽自适应：目标窄边 1920；1080 帧 scale=1.0 不做缩放。
    # ★ 2026-11-28 20:7x 实测：4K 帧缩到 1920 后，43px 的眼睛被 INTER_AREA 糊成 21px，
    #   圆度掉到 <0.5 ⇒ 直接检不到（同一帧在 4K 全分辨率上圆度 0.89、稳定命中）。
    #   所以**不在识别前缩放**：4K 就用 4K 的原始像素做连通块（代价见 _find_door_by_eyes 计时）。
    scale = 1.0
    small = bgr if scale >= 0.999 else cv2.resize(
        bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, 200), (180, 60, 255))
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    eyes = []
    for c in cnts:
        a = cv2.contourArea(c)
        if a < 30:
            continue
        (cx, cy), r = cv2.minEnclosingCircle(c)
        d = r * 2 / scale                      # 换回原尺度
        if not (min_d <= d <= max_d):
            continue
        peri = cv2.arcLength(c, True)
        # ★ 2026-11-28 20:5x：0.45 太松，闭眼门/装饰边框也能凑成"圆"⇒ 收紧到 0.58
        if peri <= 0 or 4 * np.pi * a / (peri ** 2) < 0.50:
            continue
        ox, oy = int(round(cx)), int(round(cy))
        ry = max(2, int(r * 0.45))
        patch = hsv[max(0, oy - ry):min(small.shape[0], oy + ry),
                    max(0, ox - ry):min(small.shape[1], ox + ry)]
        if patch.size == 0 or float(patch[:, :, 2].min()) > 110:
            continue                           # 中心不够黑 ⇒ 不是瞳孔
        # ★ 2026-11-28 20:5x：眼白必须**纯白**（高亮 + 低饱和），否则霓虹/白边也算眼睛
        blob = hsv[max(0, oy - max(2, int(r))):min(small.shape[0], oy + max(2, int(r))),
                   max(0, ox - max(2, int(r))):min(small.shape[1], ox + max(2, int(r)))]
        if blob.size == 0 or float(blob[:, :, 2].max()) < 220 or float(blob[:, :, 1].mean()) > 60:
            continue
        eyes.append((ox / scale, oy / scale, d, a))
    # ★ 2026-11-28 19:5x 4K 实机帧：左上角 HUD 图标也能凑出"圆度>0.45 的白圆"，
    #   配对出垃圾框（粉色占比 0.63% 被拒），还挡住了真正的单眼兜底。
    #   随意门只出现在画面中段的可行走区域 ⇒ 先把 HUD 一带的眼睛全剔除。
    _H0, _W0 = bgr.shape[:2]
    eyes = [e for e in eyes
            if 0.12 * _H0 <= e[1] <= 0.86 * _H0 and 0.05 * _W0 <= e[0] <= 0.88 * _W0]
    if not eyes:
        return None
    # 注意：这里**不能**因为"只剩 1 只眼"就返回 None —— 眼睛被角色/道具挡住时，
    # 单眼 + 粉色主体仍然是可靠的判据（见下面的单眼兜底分支）。


    best = None
    for i in range(len(eyes)):
        for j in range(i + 1, len(eyes)):
            x1_, y1_, d1, _ = eyes[i]
            x2_, y2_, d2, _ = eyes[j]
            dm = (d1 + d2) / 2
            if not (0.75 <= (d1 / max(1e-6, d2)) <= 1.33):
                continue
            if abs(y1_ - y2_) > 0.22 * dm:
                continue
            gap = ((x1_ - x2_) ** 2 + (y1_ - y2_) ** 2) ** 0.5
            if gap > 2.4 * dm or gap < 1.0 * dm:
                continue
            cy = (y1_ + y2_) / 2
            # 眼睛在画面中段偏上，别把 HUD 图标/白色文字当眼睛
            if not (0.12 * bgr.shape[0] <= cy <= 0.86 * bgr.shape[0]):
                continue
            score = -abs(gap - 1.6 * dm)        # 间距/直径比越接近 1.6 越好
            if best is None or score > best[0]:
                best = (score, x1_, y1_, x2_, y2_, dm)
    if best is None:
        # ★ 2026-11-28 18:3x：实机帧 000008 里**一只眼睛被角色挡住**（人工确认门就在那儿），
        #   两眼配对必然失败。这时退化为「单眼 + 粉色」：拿最强的那只眼睛外扩成门框。
        if not eyes:
            return None
        eyes.sort(key=lambda e: -e[2])
        _sx, _sy, _sd, _ = eyes[0]
        _half = max(_sd * 2.3, _px(bgr, DOOR_EYES_MIN_W_1080) * 0.7)
        bx1 = int(max(0, _sx - _half))
        bx2 = int(min(bgr.shape[1] - 1, _sx + _half))
        by1 = int(max(0, _sy - _sd * 2.4))
        by2 = int(min(bgr.shape[0] - 1, _sy + _sd * 4.2))
        if bx2 - bx1 < _px(bgr, DOOR_EYES_MIN_W_1080) or by2 - by1 < _px(bgr, DOOR_EYES_MIN_W_1080):
            return None
        _H1, _W1 = bgr.shape[:2]
        if by2 > 0.86 * _H1 or bx1 < 0.03 * _W1 or bx2 > 0.97 * _W1:
            return None
        _c1 = bgr[by1:by2, bx1:bx2]
        if _c1.size == 0:
            return None
        _h1 = cv2.cvtColor(_c1, cv2.COLOR_BGR2HSV)
        _p = cv2.bitwise_or(cv2.inRange(_h1, (135, 70, 70), (179, 255, 255)),
                            cv2.inRange(_h1, (0, 70, 70), (12, 255, 255)))
        if float(cv2.countNonZero(_p)) / float(_c1.shape[0] * _c1.shape[1]) < 0.25:
            return None
        return ((bx1, by1), (bx2, by2))

    _sc, ex1, ey1, ex2, ey2, dm = best
    cx = (ex1 + ex2) / 2
    cy = (ey1 + ey2) / 2
    # ★ 4K 实测门几何：门宽 ≈ 4.6×眼径、门高 ≈ 6.7×眼径，眼睛在门的上 1/3 处。
    #   原来按 3.2×dm 宽 / 3.3×dm 高外扩 ⇒ 框太小、粉色占比被天空/地面稀释而误拒。
    half_w = max(dm * 2.3, abs(ex2 - ex1) * 0.5 + dm * 1.2)
    x1 = int(max(0, cx - half_w))
    x2 = int(min(bgr.shape[1] - 1, cx + half_w))
    y1 = int(max(0, ey1 - dm * 2.4))
    y2 = int(min(bgr.shape[0] - 1, ey2 + dm * 4.2))
    if x2 - x1 < _px(bgr, DOOR_EYES_MIN_W_1080) or y2 - y1 < _px(bgr, DOOR_EYES_MIN_W_1080):
        return None
    # ★ 2026-11-28 18:1x 负样本实测：12 个"没有门"的视角里误检 2 次，都在**屏幕边缘/底部 HUD**
    #   （(226,790)-(291,857) 是左下角图标，(1799,218)-(1860,286) 是右侧灯笼）。
    #   门只可能出现在画面中段的可行走区域，加两条排除即可。
    _H, _W = bgr.shape[:2]
    if y2 > 0.86 * _H:
        return None
    if x1 < 0.03 * _W or x2 > 0.97 * _W:
        return None
    # ★ 2026-11-28 18:2x：光有"两只白圆 + 黑瞳"还会误检 UI 图标/灯笼（实测 2/12）。
    #   随意门是**粉/品红主体**，所以再要求框内粉色占比 ≥25%（眼睛 + 粉色两个条件同时成立）。
    _crop = bgr[y1:y2, x1:x2]
    if _crop.size == 0:
        return None
    _hsv = cv2.cvtColor(_crop, cv2.COLOR_BGR2HSV)
    _pink = cv2.inRange(_hsv, (135, 70, 70), (179, 255, 255))
    _pink2 = cv2.inRange(_hsv, (0, 70, 70), (12, 255, 255))     # 偏红的一端
    _ratio = float(cv2.countNonZero(cv2.bitwise_or(_pink, _pink2))) / float(_crop.shape[0] * _crop.shape[1])
    if _ratio < 0.25:
        return None
    return ((x1, y1), (x2, y2))


def _door_has_eyes(box, bgr=None) -> bool:
    """候选框里是否有**两只白眼球 + 黑瞳孔**（随意门最独特、售货机没有的特征）。

    17:4x 实机：`_find_random_door_color` 的「粉色矩形」判据把**粉色售货机**当成门
    （候选 75×88、宽高比 1.17，与真门几乎一样），于是 8 个方向各走过去 20 秒、
    一次 F 提示都没出现。真门的独特特征是两只大白眼 + 黑瞳 + V 嘴 + 金边。
    """
    import cv2
    import numpy as np

    if box is None:
        return False
    if bgr is None:
        try:
            bgr = _frame_grab()
        except Exception:                    # noqa: BLE001
            return False
    if bgr is None:
        return False
    h_img, w_img = bgr.shape[:2]
    x1, y1 = max(0, int(box[0][0])), max(0, int(box[0][1]))
    x2, y2 = min(w_img, int(box[1][0])), min(h_img, int(box[1][1]))
    if x2 - x1 < _px(bgr, DOOR_EYES_MIN_W_1080) or y2 - y1 < _px(bgr, DOOR_EYES_MIN_W_1080):
        return False
    crop = bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    H, W = crop.shape[:2]
    area = float(H * W)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, 200), (180, 60, 255))
    cnts, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # ★ 2026-12-01（作者拍板 A）：**面积下限 0.02 → 0.006** + **配对几何**。
    #   证据帧 debug/frames/20261201/0001_174815.jpg：两只白眼肉眼完整，
    #   但左眼被阮・梅的头压掉一角（面积 1272 / 156420 = 0.008）⇒ 旧下限直接筛掉 ⇒ 只数到 1 只 ⇒ 误判"无眼"。
    #   下限放低会放进碎高光，因此必须靠**配对几何**挡假阳性（半径比 / 同高 / 间距 / 在框上 60%）。
    from sr_od.app.div_uni.m7a_port import door_state as DS

    cand = []
    for c in cnts:
        a = cv2.contourArea(c)
        if not (DS.EYE_AREA_MIN_RATIO * area <= a <= 0.30 * area):
            continue
        (cx, cy), r = cv2.minEnclosingCircle(c)
        if r < 0.03 * min(H, W):
            continue
        peri = cv2.arcLength(c, True)
        # ★ 2026-11-28 20:5x：0.45 太松，闭眼门/装饰边框也能凑成"圆"⇒ 收紧到 0.58
        if peri <= 0 or 4 * np.pi * a / (peri ** 2) < 0.50:
            continue
        ox, oy = int(round(cx)), int(round(cy))
        ry = max(2, int(r * 0.45))
        patch = hsv[max(0, oy - ry):min(H, oy + ry), max(0, ox - ry):min(W, ox + ry)]
        if patch.size == 0 or float(patch[:, :, 2].min()) > 110:
            continue
        cand.append((ox, oy, r))
    if len(cand) < 2:
        return False
    # 配对：任意两球满足 半径比 / 同高 / 间距 / 都在上 60% ⇒ 认作一双眼睛
    lo_r, hi_r = DS.EYE_RADIUS_RATIO
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            ox1, oy1, r1 = cand[i]
            ox2, oy2, r2 = cand[j]
            if r2 == 0 or r1 == 0:
                continue
            ratio = r1 / r2
            if not (lo_r <= ratio <= hi_r):
                continue
            if abs(oy1 - oy2) > DS.EYE_Y_DIFF_MAX * H:
                continue
            r_avg = (r1 + r2) / 2.0
            if r_avg <= 0:
                continue
            d = ((ox1 - ox2) ** 2 + (oy1 - oy2) ** 2) ** 0.5
            if not (DS.EYE_SPACING_IN_R[0] * r_avg <= d <= DS.EYE_SPACING_IN_R[1] * r_avg):
                continue
            if max(oy1, oy2) > DS.EYE_MAX_Y_RATIO * H:
                continue
            return True
    return False


def _any_door_box(self):
    """**统一的门候选检测**：视觉 → 颜色 → ``_door_box``（YOLO 框）依次尝试。

    ★ 2026-11-28 08:2x 实机：事件区用 ``_door_box`` 看到门（cx=1839），
      而闭环绕向内部只试了 visual/color 两个检测器 ⇒ 全程 box=None、转 0 次、
      盲走 7 步。两个地方必须用**同一个**检测链，否则"看到了却走不到"。
    """
    try:
        _bgr = _frame_grab()
    except Exception:                        # noqa: BLE001
        _bgr = None
    # ★ 2026-11-28 18:0x：**先用眼睛找门**（最独特判据），视觉/颜色退为兜底
    _by_eyes = _find_door_by_eyes(bgr=_bgr)
    if _by_eyes is not None:
        return _by_eyes
    for fn in (_find_random_door_visual, _find_random_door_color):
        try:
            box = fn()
        except Exception:                    # noqa: BLE001
            box = None
        if box is None:
            continue
        # ★ 2026-11-28 17:5x：粉色售货机与门同色同形，必须用「两只白眼」再筛一层
        if _door_has_eyes(box, bgr=_bgr):
            return box
        log.info("门候选被拒（框内没有两只白眼）：%s", box)
    # ★ 2026-11-28 16:3x 实机：帧 000008 里**门就在正前方**（肉眼清清楚楚），
    #   但 visual/color 都返回 None，只有 YOLO 的 event∪door 候选检出了它
    #   ((948,306)-(1072,482))。所以候选必须作为第三条判据。
    try:
        cands = _interact_candidates(self) or []
    except Exception:                        # noqa: BLE001
        cands = []
    # ★ 2026-11-28 17:1x 实机：`_any_door_box` 把**画面顶部的粉色招牌**当成了门
    #   （(596,5)-(682,105)、(1099,21)-(1204,156)，宽 86~105px）⇒ 朝招牌转向、走进绿篱，
    #   误判成"被挡"。门是**站在地面上**的竖长方形，必须过几何关。
    plaus = [b for b in cands if _door_box_plausible(b) and _door_has_eyes(b, bgr=_bgr)]
    if plaus:
        return max(plaus, key=lambda b: (b[1][0] - b[0][0]) * (b[1][1] - b[0][1]))
    try:
        return _door_box(self)
    except Exception:                        # noqa: BLE001
        return None


# ===================== M7A 的「世界文字块」检测（diver 事件区核心） =====================
#: 只处理画面顶部这么多行（M7A utils.py:1637 —— `self.screen[:497]`）
TEXT_BLOCK_ROWS_1080 = 497
#: 事件文字中心的期望 x（M7A 用 950 = 1920/2）
TEXT_CENTER_X = 950
#: 对齐容差（M7A align_event: |950-event_text| < 50 就算对上）
TEXT_ALIGN_TOL = 50
#: 「白」阈值与通道差阈值。M7A 原值 (3, 247) 是按无损截图定的；我们的帧经 4K→1080
#: 降采样 + JPEG 压缩后边缘变糊，原值几乎检不出（帧737=0 块），放宽后正常（帧737=2 块）。
TEXT_WHITE_DIFF = 12
TEXT_WHITE_MIN = 235


def _world_text_blocks(clean: bool = False, bgr=None) -> list[tuple[int, int]]:
    """**移植 M7A `get_text_position()`**（utils/diver/utils.py:1633-1677）。

    它**不是 OCR**，而是像素启发式：画面顶部 497 行里，
    「灰度接近纯白且周围被纯黑包围」的像素 → 膨胀(8×55)/腐蚀(6×40) → 取轮廓（高≤22）
    → 返回各文字块的中心点坐标。M7A 用它在世界里找**事件名/交互文字**，
    不依赖 YOLO、不依赖 OCR，速度极快（纯 cv2）。

    `clean=True` 用更宽松的 HUD 遮罩（`event_mask_clean.jpg`），用于"数事件个数"。
    """
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port.asud import _data
    from sr_od.app.div_uni.m7a_compat import auto

    if bgr is None:
        try:
            auto.take_screenshot()
            arr = np.asarray(auto.screenshot)
        except Exception:                    # noqa: BLE001
            return []
        if arr is None:
            return []
        bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)

    h = min(TEXT_BLOCK_ROWS_1080, bgr.shape[0])   # 2026-11-29 12:3x 审查发现10：统一用 M7A 原值 497
    scr = bgr[:h]
    mask = np.zeros((h, scr.shape[1]), dtype=np.uint8)
    mask_zero = np.zeros((h, scr.shape[1]), dtype=np.uint8)
    mx = scr.max(axis=-1)
    mn = scr.min(axis=-1)
    # ★ 2026-11-28 15:3x 实测标定：M7A 原值 (diff<3, >247) 是按**无损截图**定的；
    #   我们的帧经过 4K→1080 降采样（以及录像的 JPEG 压缩），边缘变糊 ⇒ 原值几乎检不出。
    #   在 M7A 自己的事件区帧上标定：
    #       white>247/diff<3  : 帧737=0 块、帧793=4 块
    #       white>235/diff<12 : 帧737=2 块、帧793=5 块   ← 采用
    #   非事件区（战斗/奖励街景）仍 <=2 块，不会误报成群。
    mask[(mx - mn < TEXT_WHITE_DIFF) & (mx > TEXT_WHITE_MIN)] = 255          # 白
    mask_zero[(mx - mn < TEXT_WHITE_DIFF) & (mx < 21)] = 255                 # 黑（文字周边）
    mask_zero = cv2.dilate(mask_zero, np.ones((10, 30), np.uint8), iterations=1)
    mask &= mask_zero

    imgs = _data.DATA_ROOT / "imgs" / "divergent"
    try:
        if clean:
            m = cv2.imread(str(imgs / "event_mask_clean.jpg"), cv2.IMREAD_GRAYSCALE)
        else:
            m = cv2.imread(str(imgs / "event_mask.jpg"), cv2.IMREAD_GRAYSCALE)
        if m is not None:
            mm = (m > 70)
            if clean:
                mask[mm] = 0
            else:
                mask[mm[:h] if mm.shape[0] >= h else np.pad(mm, ((0, h - mm.shape[0]), (0, 0)))] = 0
    except Exception as exc:                        # noqa: BLE001
        log.debug('_world_text_blocks 忽略异常', exc)

    mask = cv2.dilate(mask, np.ones((8, 55), np.uint8), iterations=1)
    mask = cv2.erode(mask, np.ones((6, 40), np.uint8), iterations=2)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mx_area, mx_cnt = 0, None
    for c in cnts:
        _x, _y, w, hh = cv2.boundingRect(c)
        if hh > 22:
            continue
        if mx_area < w * hh:
            mx_area, mx_cnt = w * hh, c
    if mx_area < 4 or mx_cnt is None:
        return []
    _xx, yy, _ww, _hh = cv2.boundingRect(mx_cnt)
    out = []
    for c in cnts:
        x, y, w, hh = cv2.boundingRect(c)
        if w * hh >= 4 and abs(y - yy) < 20:
            out.append((x + w // 2, y + hh // 2))
    out.sort(key=lambda p: p[0])
    if len(out) == 2 and out[1][0] - out[0][0] < 150:
        out = [((out[0][0] + out[1][0]) // 2, out[0][1])]
    return out


def _event_text_x() -> int:
    """**移植 M7A `find_event_text()`**（diver.py:723-730）：取最右文字块的 x；没有则 0。"""
    blocks = _world_text_blocks(clean=True)
    if not blocks:
        return 0
    blocks.sort(key=lambda p: p[0])
    return int(blocks[-1][0])


def _steer_until_f(self, max_seconds: float = 20.0, target=None) -> bool:
    """**闭环转向走向目标**，一出现 F 提示就按（M7A 的 aim+bias 做法）。

    ★ 2026-11-28 07:5x 实机确诊：门在角色**左侧**时，"朝正前方走"会从门边走过、
      撞进商店柜台，全程没有 F（录像帧 000009 门就在身边、000013 已在柜台前）。
      根因是缺少"边走边纠正朝向"的闭环。

    做法（对 M7A ``aim_portal`` / ``portal_bias`` 的等价实现）：
      1. 每 0.3 秒检测一次目标框（默认粉色门视觉/颜色检测）；
      2. 偏差 ``bias = 框中心x - 960``；|bias| > 60 就按比例转视角（不动腿）；
      3. |bias| 小时才走一步（0.4 秒，疾跑），然后立刻重新检测；
      4. 期间 F 提示稳定出现 ⇒ 按 F 系列（含确认），返回 True。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()
    started = time.monotonic()
    turns = walks = 0
    blocked = 0        # 连续被挡次数（闭环走动判定）
    _decide("steer", phase="start", max_seconds=max_seconds)
    while time.monotonic() - started < max_seconds:
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("转向走的过程中阶段已推进：%r", _stage_text())
            _decide("steer", result="stage_changed", turns=turns, walks=walks)
            return True
        if _f_prompt_stable(2, 0.12):
            lab = _prompt_label()
            if _is_craft_device(lab):
                log.info("F 提示来自「%s」（台座）⇒ 侧移离开", lab)
                if not _strafe_checked("d", 1.0):
                    _strafe_checked("a", 1.0)     # 右侧被挡就试左侧
                time.sleep(0.3)
                continue
            # 2026-11-29 11:2x（作者：白名单制，不用黑名单）：F 只按白名单里的标签，其余一律跳过
            if not _should_press_f(lab):
                # 2026-11-29 12:3x 审查发现5：读不到标签(lab 为空)也不许按；
                #   而且这里不能 return 把整段绕向工作丢掉，跳过本轮继续绕。
                log.info("F 标签=%r 不在白名单 ⇒ 不按，继续绕向", lab)
                continue
            log.info("闭环绕向到位：F 提示=%r ⇒ 按 F", lab)
            if _press_f_series(key0):
                _decide("steer", result="success", via="pressed_f", turns=turns, walks=walks)
                return True
            time.sleep(1.0)
            continue
        box = target() if target is not None else _any_door_box(self)
        if box is None:
            # 目标暂时不可见 ⇒ 向前小步试探（可能刚走出视野/被遮挡）
            if not _walk_checked(0.45, sprint=True):
                blocked += 1
                # ★ 2026-11-28 15:5x：连续走不动 ⇒ 别硬顶，先转一点换个方向（闭环纠偏）
                if blocked >= 2:
                    log.info("连续 %d 次走动无效（被挡）⇒ 转向换方向", blocked)
                    _turn_step("door_in_view_center", "fine")
                    blocked = 0
                    turns += 1
            else:
                blocked = 0
            walks += 1
            continue
        (x1, _y1), (x2, _y2) = box
        cx = (x1 + x2) // 2
        bias = cx - REF_CX
        if abs(bias) > 60:
            deg = max(-28.0, min(28.0, bias / 14.0))     # 偏差 -> 转向角（比例控制）
            _turn_ctx("door_in_view_center", "fine", deg / 120.0)
            turns += 1
            time.sleep(0.18)
        else:
            _walk(0.4, sprint=True, stop_on_enemy=True)
            walks += 1
    _decide("steer", result="timeout", turns=turns, walks=walks)
    log.info("闭环绕向 %.0f 秒未触发 F（转 %d 次 / 走 %d 步）", max_seconds, turns, walks)
    return False


def _try_exit_candidates(self, max_candidates: int = 6, per_try: float = 8.0) -> bool:
    """**逐扇排除候选门**：靠近 → 等 F → 无 F 就记"假门"并换下一扇。

    ★ 2026-11-28 08:2x 实机：3/13 奖励区正前方那扇粉门，闭环绕向 14 秒 + 直走 10 秒
      都没有 F ⇒ 是**装饰门**（DU 区域里确实有）。M7A 在别处能进，说明真门是另一扇。

    做法：
      1. 取当前视野里的门候选（视觉/颜色），若同一扇（签名相同）已试过就转 60°；
      2. 未试过的 ⇒ 闭环绕向靠近（``_steer_until_f``），出 F 即成功；
      3. 不成 ⇒ 登记签名冷却（``_note_door_try``）+ 转 90° 换扇；
      4. 试满 ``max_candidates`` 扇都没成 ⇒ 返回 False（交给"重置位置重来"）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()
    tried: list[tuple] = []
    for i in range(max_candidates):
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("排除候选门过程中阶段已推进：%r", _stage_text())
            return True
        box = _any_door_box(self)
        if box is None:
            log.info("候选门第 %d/%d 次：视野内没有门 ⇒ 转 60° 继续找", i + 1, max_candidates)
            _turn_step("after_battle_find_door", "search")
            time.sleep(0.3)
            continue
        sig = _door_sig(box)
        if any(abs(sig[0] - t[0]) <= 40 and abs(sig[1] - t[1]) <= 40 for t in tried):
            log.info("候选门第 %d/%d 次：还是刚才那扇（签名=%r）⇒ 转 90° 换方向",
                     i + 1, max_candidates, sig)
            _turn_step("after_battle_find_door", "search")
            time.sleep(0.3)
            continue
        tried.append(sig)
        (x1, _y1), (x2, _y2) = box
        log.info("候选门第 %d/%d 扇：cx=%d 宽 %d 签名=%r ⇒ 闭环绕向靠近（等 F）",
                 i + 1, max_candidates, (x1 + x2) // 2, x2 - x1, sig)
        _note_door_try(sig)
        if _steer_until_f(self, max_seconds=per_try):
            return True
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("靠近候选门后阶段已推进：%r", _stage_text())
            return True
        log.info("该门 %.0f 秒内没出 F ⇒ 判为装饰门，登记冷却并换扇", per_try)
        _back_off_door(self)
    log.info("已排除 %d 扇候选门都没出 F", len(tried))
    _decide("exit_candidates", tried=len(tried), ok=False)
    return False


def _exit_by_walk_and_reenter(self, tries: int = 3, walk_seconds: float = 12.0) -> bool:
    """**照 M7A 的做法**过区：直走 + 轮询 F；走不通就"重置位置"再走。

    ★ 2026-11-28 04:1x 由 1049 帧实机录像标定（debug/m7a_ref/20261128-001229-m7a-run）：
      参考实现进门的工作方式极简 ——
        1. ``forward_until``：**按住 W 一直走**，只要出现 F 提示就按（``check_text=0``，
           连文字都不比对）；录像里 `[F] 随意门` 只在帧 610~612（门贴脸 1~2 m）才出现；
        2. 走不到就 "战术退出"（``close_and_exit(to_exit=False)`` = 我们的重置位置），
           重进后**角色会面向出口**，再直走即可 —— 录像里事件区那轮正是
           `尝试重新进入当前关卡` → 40 秒后 `成功进入随意门`。

    我们原先"3 位置 × 8 方向环视 + 90 秒巡逻"是在**赌方向**；M7A 靠重置把方向归位。
    """
    key0 = _stage_key()
    for i in range(tries):
        if self.stage_finish or self.end_loop:
            return False
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("阶段已推进：%r", _stage_text())
            return True
        log.info("直走 %.0f 秒 + 轮询 F（第 %d/%d 次；M7A forward_until 等价）",
                 walk_seconds, i + 1, tries)
        if _walk_until_f_or_stage(self, max_seconds=walk_seconds):
            return True
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("直走后阶段已推进：%r", _stage_text())
            return True
        if i + 1 >= tries:
            break
        log.info("直走 %.0f 秒没遇到 F ⇒ **重置位置**（M7A 战术退出；重进后角色面向出口）",
                 walk_seconds)
        try:
            if _our_re_enter(self):
                time.sleep(2.0)
                key0 = _stage_key()
                continue
            log.warning("重置位置失败 ⇒ 停止这条策略")
            break
        except Exception as exc:             # noqa: BLE001
            log.warning("重置位置异常：%s: %s", type(exc).__name__, exc)
            break
    return False


def _turn_ctx(reason: str, scope: str, dx: float, duration: float = 0.35) -> bool:
    """**转视角的唯一受控入口**（带 move_policy 检查）。

    约定（2026-11-29 作者要求收口）：除 `_turn_ctx` / `_turn_guarded` 内部，
    **任何地方都不许裸调 `_turn_camera`**；`stage_order_test` 会静态断言这一点。
    """
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    if _EVENT_FLOW.get("on") and reason == "after_battle_find_door":
        log.info("转视角被拒绝：事件流程进行中不许扫门转向（dx=%.2f）", dx)
        _decide("turn_denied", reason=reason, why="event_flow")
        return False
    if not MP.turn_allowed(reason, scope):
        log.info("转视角被策略拒绝：%s/%s（dx=%.2f）", reason, scope, dx)
        # ★ 2026-12-31（作者：统一日志 .log/div_uni.log）：改走 log.info
        log.info(f"转视角被拒：reason={reason!r} scope={scope} dx={dx:+.4f}"
                 f"（不在 TURN_POLICY 或该级不允许）")
        _decide("turn_denied", reason=reason, scope=scope)
        return False
    _turn_camera(dx, duration)
    # ★ 2026-11-30（作者要求）：**每转一步就留一帧**，以后离线回放做仿真测试
    try:
        from sr_od.app.div_uni.m7a_port import recorder as _rec

        _rec.record("turn", _frame_grab(), reason=reason, scope=scope,
                    dx=round(float(dx), 4), deg=round(float(dx) * 120.0, 2))
    except Exception:                        # noqa: BLE001
        pass
    return True


def _turn_step(reason: str, scope: str, sign: float = 1.0) -> bool:
    """**固定步长转视角的唯一入口**（作者 2026-11-30 裁定 B）。

    角度**只能**来自 `TURN_PARAMS[scope]["dx_ratio"]` —— 调用方不许再传角度。
    闭环修正（例如 PI 用偏差算 dx）仍然走 `_turn_ctx(..., dx=...)`，那是"算出来的量"，
    不是"参数"。闸门 `single_impl` 会拦 `_turn_ctx(...)` 里的数字字面量。
    """
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    prm = MP.TURN_PARAMS.get(scope) or {}
    dx = float(prm.get("dx_ratio", 0.0)) * (1.0 if sign >= 0 else -1.0)
    if not dx:
        log.warning("_turn_step：%s 档没有 dx_ratio，拒绝转动", scope)
        return False
    return _turn_ctx(reason, scope, dx)


def _turn_guarded(reason: str, scope: str, times: int = 1) -> int:
    """**受控转视角**：所有转视角都必须走这里（策略见 move_policy.TURN_POLICY）。

    返回实际转动次数。未登记/不允许 ⇒ 一次都不转，并记 decision（fail-closed）。
    """
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    if not MP.turn_allowed(reason, scope):
        log.info("转视角被策略拒绝：场景=%s 等级=%s", reason, scope)
        _decide("turn_camera", reason=reason, scope=scope, allowed=False)
        return 0
    params = MP.turn_params(scope)
    n = max(1, min(int(times), int(params.get("max_times", 1))))
    dx = float(params.get("dx_ratio", 0.14))
    for _ in range(n):
        _turn_camera(dx)
        time.sleep(0.2)
    _decide("turn_camera", reason=reason, scope=scope, times=n)
    return n

#: 找门时的"单步转角"（0.15 ≈ 18°）与最大步数（20 步 ≈ 360°）。
#  ★ 2026-11-29 16:4x 作者指出「我明明看着视角在转、门也扫过不止一次」⇒ 根因是**采样步长**：
#    旧实现每步转 74°，而一扇门在屏幕上只占约 15~20° 视角 —— 74° 的采样间隔会**整个跳过**它。
#    采样定理：采样间隔必须小于目标角宽。18° < 门角宽 ⇒ 一圈内至少命中 1~2 次。
#  ★ 2026-11-29 16:5x 作者：「那你转那么快干啥，赶着投胎啊」⇒ 放慢：
#    单步 0.08（≈10°，比门的角宽 15~20° 小得多，不会跨过它）+ 每步停 0.30s 等画面稳定，
#    36 步 ≈ 360°。整圈约 20 秒，但**每一步都稳**，不会因为转太快糊掉或跳帧。
_DOOR_SCAN_STEP = 0.08
#: ★ 2026-11-29 16:4x（作者实测观察：只转了半圈多）⇒ 至少扫 **2 整圈**。
#   实测单步 0.08 只转约 5°（不是名义 9.6°），所以一圈需要约 72 步；2 圈 = 144 步。
#   找到门立即 break，所以最坏情况才走满。
_DOOR_SCAN_STEPS = 144
_DOOR_SCAN_SETTLE = 0.30


#: 键名 → (虚拟键码, 扫描码)。**只用原始 SendInput**，见 `_send_key_raw` 的说明。
_RAW_VK = {
    "w": (0x57, 0x11), "a": (0x41, 0x1E), "s": (0x53, 0x1F), "d": (0x44, 0x20),
    "f": (0x46, 0x21), "e": (0x45, 0x12), "q": (0x51, 0x10), "r": (0x52, 0x13),
    "esc": (0x1B, 0x01), "tab": (0x09, 0x0F), "space": (0x20, 0x39),
    "shift": (0x10, 0x2A),
}


def _input_locked(fn):
    """★ 2026-12-29（优化 3，作者）：整函数持有全局输入锁（automation._INPUT_LOCK，RLock）。"""
    from functools import wraps

    @wraps(fn)
    def _w(*a, **k):
        from sr_od.app.div_uni.m7a_compat import automation as _ai
        with _ai._INPUT_LOCK:
            return fn(*a, **k)

    return _w


@_input_locked
def _send_key_raw(name: str, up: bool = False) -> bool:
    """**唯一可靠的按键通道**：直接 SendInput（40 字节 INPUT + 扫描码）。

    2026-11-29 20:3x 对照实验（作者要求"做实验"）：
      · 同样按住 W 2.5 秒，`bridge.current_input().key_down("w")` ⇒ 门框宽度 **187→187（没动）**；
      · 换成这段原始 SendInput ⇒ 门框宽度 **187→244（+57px，真的走了）**。
      当前台窗口确实是游戏（hwnd 一致）。也就是说 OneDragon 输入包装那条路
      **键按了但游戏不收**（鼠标有效、键盘无效），所以键盘一律走这里。
    """
    _obs_invalidate()          # ★ P1：发过输入 ⇒ 观测快照作废（动作后必须重抓）
    import ctypes
    from ctypes import wintypes

    vk_scan = _RAW_VK.get(str(name).lower())
    if vk_scan is None:
        return False
    # ★ 2026-11-30（L9 闸门）：发输入前**必须**确认游戏在前台，
    #   否则键发给别的窗口 ⇒ 游戏收不到 ⇒ 调用方以为没生效而反复重发（"疯狂按 ESC"）。
    try:
        _ensure_foreground()
    except Exception:                        # noqa: BLE001
        pass

    vk, sc = vk_scan
    u = ctypes.WinDLL("user32", use_last_error=True)

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", _KI), ("mi", _MI)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    flags = (0x0002 | 0x0008) if up else 0x0008        # KEYUP / SCANCODE
    inp = _INPUT(type=1)
    inp.ki = _KI(vk, sc, flags, 0, None)
    ok = bool(u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))
    if ok and not up:          # ★ 2026-12-28：动作钩子（按下才算一次动作；up 不记，免得一按两帧）
        _notify_input_action()
    return ok


def _cursor_mid_phys() -> tuple[int, int] | None:
    """画面中心的**物理像素**坐标（以当前帧为准）。"""
    try:
        f = _frame_grab()
        if f is None:
            return None
        return int(f.shape[1] // 2), int(f.shape[0] // 2)
    except Exception:          # noqa: BLE001
        return None


def _park_cursor_mid() -> bool:
    """把光标挪到画面正中（物理像素，同 `_send_click_norm` 的那套坐标系）。

    ★ 2026-12-15：原来这里把 **4K 参考坐标**（REF_CX, REF_H//2）传给了 auto 的鼠标接口：
      · 没装 bridge 时 `_InputSender.mouse_move` 吃**物理像素** ⇒ 4K 上正好是屏中心（偶然对）
      · 装了 bridge 时 `PcControllerInput.mouse_move` 吃**标准 1920×1080** 坐标
        ⇒ (1920,1080) 越界 ⇒ `鼠标移动越界（非游戏窗口区域）: (1920, 1080)`
        （连续跑日志里每次开怪前都报这一条，平A前的"挪光标"其实没生效）
    统一用帧中心物理像素 `SetCursorPos`，不依赖 backend 的坐标空间。
    """
    _obs_invalidate()          # ★ P1：发过输入 ⇒ 观测快照作废（动作后必须重抓）
    try:
        _ensure_foreground()
    except Exception:          # noqa: BLE001
        pass
    pt = _cursor_mid_phys()
    if pt is None:
        return False
    try:
        import ctypes
        ctypes.windll.user32.SetCursorPos(int(pt[0]), int(pt[1]))
        return True
    except Exception:          # noqa: BLE001
        return False


@_input_locked
def _send_click_norm(rx: float, ry: float) -> bool:
    """按**画面比例**点击（0~1）。用 SetCursorPos + SendInput 左键，与点击通道一致。"""
    _obs_invalidate()          # ★ P1：发过输入 ⇒ 观测快照作废（动作后必须重抓）
    import ctypes
    from ctypes import wintypes

    # ★ 2026-11-30（L9 闸门）：发输入前**必须**确认游戏在前台，
    #   否则键发给别的窗口 ⇒ 游戏收不到 ⇒ 调用方以为没生效而反复重发（"疯狂按 ESC"）。
    try:
        _ensure_foreground()
    except Exception:                        # noqa: BLE001
        pass
    frame = _frame_grab()
    if frame is None:
        return False
    x = int(rx * frame.shape[1])
    y = int(ry * frame.shape[0])
    u = ctypes.WinDLL("user32", use_last_error=True)

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", _MI), ("ki", _KI)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    u.SetCursorPos(x, y)
    time.sleep(0.12)
    # ★ 2026-12-29（优化 2，作者）：**点击前光标校验 + 补移**（与 click_phys 的 re_pin 同款）——
    #   任何东西（一条龙截图钩子 / 别的线程）把光标挪走 ⇒ SetCursorPos 白设 ⇒ 点空。
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as _fo_cn

        _cur = _fo_cn._cursor_pos()
        _re = 0
        while _cur is not None and _re < 3 and (abs(_cur[0] - x) > 1 or abs(_cur[1] - y) > 1):
            _re += 1
            log.warning("_send_click_norm：光标被挪到 %s（不是目标 %d,%d）⇒ 补移（第 %d 次）",
                        _cur, int(x), int(y), _re)
            _fo_cn._sendinput_move_abs(int(x), int(y))
            u.SetCursorPos(x, y)
            time.sleep(0.02)
            _cur = _fo_cn._cursor_pos()
    except Exception:                     # noqa: BLE001
        pass
    for flags in (0x0002, 0x0004):
        inp = _INPUT(type=0)
        inp.mi = _MI(0, 0, 0, flags, 0, None)
        u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.05)
    _notify_input_action()     # ★ 2026-12-28：动作钩子（快照作废 + 动作级持续存证）
    return True


def _ocr_norm(crop) -> str:
    """按比例裁一块做 OCR（失败返回空串）。"""
    try:
        from sr_od.app.div_uni.m7a_compat import auto as _auto

        return (_auto.get_single_line_text(crop=crop, max_retries=1) or "").strip()
    except Exception:                        # noqa: BLE001
        return ""


def _handle_panels_until_stage(max_rounds: int = 8) -> bool:
    """过门后的**面板链**处理（作者 2026-11-29 20:0x 实测确认存在）。

    过门之后会连续弹一串全屏面板，**期间阶段行是空的**，实测链为：
      财猫面具(点空白) → 选择你的奇迹(选卡+确认) → 信标已部署(点空白)
      → 选择下一站/选择一张站点卡(选卡+确定) → 获得物品(点空白) → 才回到地图

    判据只用 OCR 关键词 + 固定比例坐标，不猜：
      · 底部提示含「点击空白」      ⇒ 点空白 (0.5, 0.90)
      · 标题含「站点卡 / 选择下一站」⇒ 点中间卡 (0.50, 0.53) → 点「确定」(0.605, 0.912)
      · 标题含「你的奇迹」          ⇒ 点左边卡 (0.347, 0.53) → 点「确认」(0.605, 0.912)
      · 其它未知界面                ⇒ 点空白兜底，并记录 decision
    每轮结束重新 OCR 阶段行，出现即成功。
    """
    _ensure_action_evidence_hook()     # ★ 2026-12-29：入口链/面板链同样要挂动作存证钩子（与 flow 单步同步）
    for i in range(max_rounds):
        st = _stage_text()
        if st:
            log.info("面板链：第 %d 轮后阶段行恢复：%r", i, st)
            return True
        # ★ 2026-12-21（run52）：面板链不是自己一套关键词状态机 —— 先查状态机 `_screen_kind`：
        #   界面=settle_report（结算报告页）⇒ 停手，把控制交回主循环/flow 的 settle_report 分支收尾。
        try:
            _ck_pn = _screen_kind()
        except Exception:                        # noqa: BLE001
            _ck_pn = ""
        if _ck_pn == "settle_report":
            log.info("面板链：界面=settle_report（结算报告页）⇒ 停手，交回主循环收尾")
            return False
        hint = _ocr_norm((0.28, 0.86, 0.44, 0.10))
        title = _ocr_norm((0.20, 0.08, 0.60, 0.12))
        if "空白" in hint:
            log.info("面板链：%r ⇒ 点空白关闭", hint)
            _send_click_norm(0.5, 0.90)
        elif "站点卡" in title or "下一站" in title:
            log.info("面板链：%r ⇒ 选中间站点卡 + 确定", title)
            _send_click_norm(0.50, 0.53)
            time.sleep(0.6)
            _send_click_norm(0.605, 0.912)
        elif "奇迹" in title:
            log.info("面板链：%r ⇒ 选左边卡 + 确认", title)
            _send_click_norm(0.347, 0.53)
            time.sleep(0.6)
            _send_click_norm(0.605, 0.912)
        else:
            log.info("面板链：未知界面（提示=%r 标题=%r）⇒ 点空白兜底", hint, title)
            _decide("panel_chain", phase="unknown", hint=hint, title=title)
            _send_click_norm(0.5, 0.90)
        time.sleep(1.6)
    return bool(_stage_text())


def _approach_door_until_f(max_seconds: float = 8.0):
    """**按作者要求：看到门就直接往前走**，边走进边等 F 提示。

    返回 "f_pressed" / "blocked" / "enemy_seen" / "timeout"。

    为什么不用 `_walk_f_gated`：它靠**整屏像素差**判"有没有动"。实测在"相机贴近角色/
    门发光特效"的场景下像素差只有 2~3，被误判成"没动"⇒ 直接去过重置（作者当场质疑：
    "你刚刚不都识别到门了吗，为什么不直接前进"）。
    这里改成**语义化进度判据**：门框宽度是否在变大（= 正在靠近）。
    """
    import time as _t

    key0 = _stage_key()
    _t0 = _t.time()
    _last_w = 0
    _stall = 0.0
    _send_key_raw("w", up=False)
    try:
        while _t.time() - _t0 < max_seconds:
            _t.sleep(0.3)
            lab = _prompt_label() or ""
            if _should_press_f(lab):
                log.info("走向门：%.1fs 出现 F 提示=%r", _t.time() - _t0, lab)
                _send_key_raw("w", up=True)
                if not _press_f_series(key0, label_hint=lab):
                    return "timeout"
                _handle_panels_until_stage()      # 过门后的面板链（阶段行为空）
                return "f_pressed"
            # 每 0.9 秒看一次门框宽度（变大=在靠近）
            if int((_t.time() - _t0) * 10) % 9 == 0:
                if _see_enemy_fast_or_ocr():
                    log.info("走向门：路上看到敌人名牌 ⇒ 停止前进，交回开怪")
                    _send_key_raw("w", up=True)
                    return "enemy_seen"
                b = _frame_door_box()
                if b is None:
                    _stall += 0.9
                else:
                    w = b[1][0] - b[0][0]
                    if w <= _last_w * 1.03:
                        _stall += 0.9
                    else:
                        _stall = 0.0
                        _last_w = w
                if _stall >= 3.0:
                    log.info("走向门：连续 3 秒门框没变大 ⇒ 判定被挡")
                    _send_key_raw("w", up=True)
                    return "blocked"
    finally:
        try:
            _send_key_raw("w", up=True)
        except Exception:                    # noqa: BLE001
            pass
    return "timeout"

def _exit_door_strict(turns: int = _DOOR_SCAN_STEPS, allow_search: bool = True) -> str:
    """**过门唯一入口**（I7 规格 v1，2026-11-29 作者逐条确认）。

    设计意图（作者原话）：「不管是旋转 2 圈扫描，还是居中扫描，在找不到的时候都重置位置」。
    作者拍板：① 重置 **1 次**；② SEARCH 扫 **2 圈**；③ **居中不收敛也算找不到**；④ 步长 **9°/步 × 80 步**；
    ⑤ 重置后仍无门 ⇒ **BLOCKED**（不许再扫）。

    状态机（终态只有三个）：
        M1 判门 → 有门 ⇒ M3(FINE)
        M2 SEARCH 2 圈（9°/步、每步检测、命中即停）→ 2 圈无门 ⇒ R
        M3 FINE 居中（`_turn_to_door`，死区 60px、≤14 轮）→ 不收敛 ⇒ R
        M4 走近（`_approach_door_until_f`，≤20s，边走边查 F）→ 20s 无 F ⇒ R；遇敌 ⇒ 交回开怪
        M5 面板链 + 验阶段 → 阶段变了 ⇒ EXIT_PASSED；没变 ⇒ R
        R  重置位置（**只 1 次**）→ 重进后判门：有 ⇒ M3；无 ⇒ BLOCKED

    **禁止**（`door-fallback-budget` 闸门静态检查）：`_long_sweep` / `_try_exit_candidates`
    / `_exit_by_walk_and_reenter` / 盲走扫场。这些是 r99 空转 150 秒的来源。
    """
    key0 = _stage_key()
    _resets = 0
    # ★ 2026-12-22（run53）：入口已是结算报告页 ⇒ 不发任何动作，直接交回（check_click_return 收尾）。
    #   以前只在 `_our_battle_stage`/`_battle_step` 入口查 `_screen_kind()`；进入后过门链返回
    #   SETTLE_REPORT 的调用方又只认 EXIT_PASSED ⇒ 同一类 bug 从「入口」漏到「内部终态」。
    try:
        if _screen_kind() == "settle_report":
            log.info("过门链：入口已是结算报告页 ⇒ 不发动作，交回主循环收尾")
            _decide("door_v2", phase="settle_report_at_entry")
            return "SETTLE_REPORT"
    except Exception:                        # noqa: BLE001
        pass
    # ★ 参数来自 move_policy.TURN_PARAMS（唯一参数源），不再在本地硬编码
    from sr_od.app.div_uni.m7a_port import move_policy as _MP

    _prm = _MP.TURN_PARAMS[_MP.TURN_SEARCH]
    _search_step_deg = float(_prm["dx_ratio"]) * 120.0
    _search_steps = int(_prm.get("max_steps", 80))
    _decide("door_v2", phase="enter", search_steps=_search_steps, step_deg=_search_step_deg)

    def _terminal(name: str, ok: bool) -> str:
        # ★ 2026-12-17：原来 `return ok`（bool），可**所有调用方**都按字符串比：
        #   `if _exit_door_strict() == "EXIT_PASSED"`（5288/5979/6048/8416）——
        #   `True == "EXIT_PASSED"` 恒 False ⇒ 过门链**永远被当成失败**（`过门链成功：已过区` 从不打印）。
        #   现在返回终态名（str），与调用方一致。
        log.info("过门终态 = %s", name)
        _decide("door_v2", terminal=name, ok=ok, resets=_resets)
        return name

    def _judge_door(fast: bool = False):
        """判门：模板优先/眼睛兜底。``fast=True`` 只跑模板（SEARCH 每步用）。"""
        try:
            return _frame_door_box(fast=fast)
        except Exception as exc:             # noqa: BLE001
            log.warning("判门异常 %s: %s", type(exc).__name__, exc)
            return None

    def _search_two_rounds():
        """M2：SEARCH 转 2 圈，每步检测，命中即停。

        ★ 2026-12-21（run44）：**近门（门占半屏）时整门模板分只有 0.37<0.50 ⇒ `_judge_door(fast=True)` 找不到**
          （帧 0320 实测模板 0.373、眼睛法 1.5s 得 (1794,0)-(3075,1842)）⇒ SEARCH 转 720° 也「找不到门」。
          但门就在跟前时 **F 提示「随意门」已经出现**（同一帧 OCR 到）⇒ 模板不中时用**提示带 crop OCR**
          （~0.5s/步）兜底：见「随意门」⇒ **不居中**（近门居中会超时，run43 45/61 步就是）直接按 F，
          过场/面板链后验阶段行；成功返回哨兵 ``"PROMPT_PASSED"``（调用方直接 EXIT_PASSED）。
        """
        for i in range(_search_steps):
            _turn_step("after_battle_find_door", "search")
            time.sleep(0.28)
            box = _judge_door(fast=True)      # ★ 实测：全链 6.6s/步 ⇒ SEARCH 必须用 fast(0.9s)
            if box is None:
                _fr = None
                try:
                    _fr = _frame_grab()
                    _rows = _ocr_crop_rows(_fr, PROMPT_BAND_CROP) if _fr is not None else []
                except Exception as exc:          # noqa: BLE001
                    log.debug("SEARCH 提示带 OCR 失败：%s", exc)
                    _rows = []
                _labp = ""
                for _row in _rows:
                    _tt = (_row[0] or "").strip() if isinstance(_row, (list, tuple)) else ""
                    if _tt and _is_random_door_label(_tt):
                        _labp = _tt
                        break
                if _labp:
                    log.info("SEARCH 第 %d/%d 步 模板未中（近门）但 F 提示=%r ⇒ 直接按 F（不居中）",
                             i + 1, _search_steps, _labp)
                    _decide("door_v2", phase="search_prompt_hit", step=i + 1)
                    if _press_f_series(None, label_hint=_labp):
                        _handle_panels_until_stage()
                        k1 = _stage_key()
                        if k1 is None or key0 is None or _progress_key(k1) != _progress_key(key0):
                            log.info("过门成功（SEARCH 提示路径）：阶段 %r → %r", key0, k1)
                            return "PROMPT_PASSED"
            if box is not None:
                log.info("SEARCH 第 %d/%d 步命中门 %r", i + 1, _search_steps, box)
                _decide("door_v2", phase="search_hit", step=i + 1)
                return box
            if (i + 1) % 20 == 0:
                log.info("SEARCH：已转 %d/%d 步（%d 度 ≈ %.1f 圈）",
                         i + 1, _search_steps, int((i + 1) * _search_step_deg),
                         (i + 1) * _search_step_deg / 360.0)
        return None

    def _center_and_pass(box):
        """M3+M4+M5：居中 → 走近 → 按 F → 面板链 → 验阶段。返回 True/False/None(遇敌)。"""
        try:
            centered = bool(_turn_to_door(box))
        except Exception as exc:             # noqa: BLE001
            log.warning("居中异常 %s: %s", type(exc).__name__, exc)
            centered = False
        if not centered:
            log.info("FINE 居中未收敛（作者口径：也算'找不到'）⇒ 走重置")
            _decide("door_v2", phase="center_failed")
            return False
        res = _approach_door_until_f(20.0)
        if res == "enemy_seen":
            log.info("走近途中遇敌 ⇒ 交回上层开怪（不算失败）")
            _decide("door_v2", phase="enemy_on_the_way")
            return None
        if res != "f_pressed":
            log.info("走近失败（%s）⇒ 走重置", res)
            _decide("door_v2", phase="approach_failed", result=res)
            return False
        _handle_panels_until_stage()
        try:
            _ck_p = _screen_kind()
        except Exception:                        # noqa: BLE001
            _ck_p = ""
        if _ck_p == "settle_report":
            log.info("按 F 后到了结算报告页（settle_report）⇒ 不算失败，交回主循环收尾")
            _decide("door_v2", phase="settle_report")
            return "SETTLE_REPORT"
        k1 = _stage_key()
        if k1 is not None and key0 is not None and _progress_key(k1) != _progress_key(key0):
            log.info("过门成功：阶段 %r → %r", _stage_text(), _stage_text())
            return True
        log.info("按 F 后面板链走完但阶段没变 ⇒ 走重置")
        _decide("door_v2", phase="stage_unchanged", key0=list(key0 or ()), key1=list(k1 or ()))
        return False

    box = _judge_door()
    if box is None:
        if allow_search:
            log.info("原地无门 ⇒ SEARCH 转 2 圈（9°×80）")
            box = _search_two_rounds()
        else:
            # ★★ 2026-11-30 作者裁定：**首次搜索只能用 FINE**（SEARCH 一步 9° 也会跳过事件）。
            #   FINE 扫 ±45°（6°/步，共 15 步）仍无门 ⇒ 直接走重置分支。
            _fine_step = _MP.TURN_PARAMS[_MP.TURN_FINE]["dx_ratio"] * 120.0
            _fine_steps = int(round(45.0 / max(1e-6, _fine_step)))
            log.info("首次搜索 ⇒ 只做 FINE 扫 ±45°（%.0f°/步 × %d 步），不用 SEARCH",
                     _fine_step, _fine_steps)
            box = None
            # ★ 2026-11-30 作者裁定：**左右扫 + 回正**
            #   （原来 sign=+1 单向转 8 次 = +48°，把镜头推到了事件背面）
            #   右扫 h 步 → 左扫 2h 步（覆盖到 −h 步）→ 回正 h 步：结束时朝向与开始时一致。
            box = None
            _h = max(1, _fine_steps // 2)
            _plan = ([+1] * _h) + ([-1] * (2 * _h)) + ([+1] * _h)
            for _i, _sg in enumerate(_plan, 1):
                _turn_step("event_area_enter", _MP.TURN_FINE, sign=_sg)
                box = _judge_door(fast=True)
                if box is not None:
                    log.info("FINE 扫第 %d/%d 步命中（覆盖 ±%d°）", _i, len(_plan), _h * 6)
                    break
            if box is None:
                log.info("FINE 左右扫完 %d 步（已回正）仍无门", len(_plan))
    if box == "PROMPT_PASSED":                       # ★ 2026-12-21：SEARCH 提示路径已按 F 过区
        return _terminal("EXIT_PASSED", True)
    if box is not None:
        r = _center_and_pass(box)
        if r is True:
            return _terminal("EXIT_PASSED", True)
        if r is None:
            return _terminal("ENEMY_SEEN", False)
        if r == "SETTLE_REPORT":
            return _terminal("SETTLE_REPORT", False)

    # ---- R：重置位置（只允许 1 次）----
    if _resets < 1:
        _resets += 1
        log.info("找不到门 ⇒ 重置位置（第 %d/1 次，暂离重进约 25s）", _resets)
        _clear_ev_marks("过门链重置后")
        _decide("door_v2", phase="reset", count=_resets)
        try:
            _reset_position_closed(timeout=90.0)
        except Exception as exc:             # noqa: BLE001
            log.warning("重置异常 %s: %s", type(exc).__name__, exc)
        time.sleep(1.0)
        box2 = _judge_door()
        if box2 is not None:
            log.info("重置后门在视野内 ⇒ 直接居中（不再扫描）")
            _decide("door_v2", phase="after_reset_door")
            r2 = _center_and_pass(box2)
            if r2 is True:
                return _terminal("EXIT_PASSED_AFTER_RESET", True)
            if r2 is None:
                return _terminal("ENEMY_SEEN", False)
            if r2 == "SETTLE_REPORT":
                return _terminal("SETTLE_REPORT", False)
        return _terminal("BLOCKED", False)

    return _terminal("BLOCKED", False)


def _ours_advance_after_battle(self, before: str, max_wait: float = 20.0) -> bool:
    """过区：**统一走 I7 过门链**（作者 2026-11-29 裁定 A）。

    ★ 原来这里是一串 5 层旧兜底（逐扇排除 5×7s → 闭环绕向 18s → 直走+重进 3×12s
      → 对准区域标签 → 盲走 20s），r100 实测在"奖励区、门只有背面"时原地空转 91 秒。
      作者口径：「找不到门的正面就应该直接去重置位置」。
      现在只调 `_exit_door_strict()`：判门 → SEARCH 2 圈 → FINE 居中 → 走近 → F
      → 面板链 → 验阶段；失败自己重置 1 次，仍不行返回 BLOCKED。
    """
    res = _exit_door_strict()
    if res == "EXIT_PASSED":
        log.info("过门链成功：已过区")
        return True
    if res == "ENEMY_SEEN":
        log.info("过门链终态=ENEMY_SEEN ⇒ 交回上层开怪")
        _decide("advance_after_battle", result="enemy_seen")
        return False
    log.warning("过门链终态=%s ⇒ 本区不再漫游，上报 blocked", res)
    _decide("advance_after_battle", result=str(res))
    return False



#: 开怪用的「Z」模板与阈值（2026-11-29 从被删的旧兜底块里**恢复**：
#  上次我用正则整段替换 `_ours_advance_after_battle` 时，把夹在两个函数之间的
#  这两个模块级常量一起删掉了 ⇒ ruff F821。教训：按函数替换会吃掉函数之间的常量。）
Z_THRESHOLD = 0.96
Z_TEMPLATE = "./assets/asud/imgs/divergent/z.jpg"


def _check_divergent_z() -> bool:
    """顶部「Z」提示是否出现（= 前方有可攻击目标）。

    ★ 2026-11-29 12:1x 修 r65 实测的**误报**（日志出现 Z=True 但 名牌=False）：
        旧实现只要顶部 OCR 到「等级N」就返回 True ⇒ 任何带等级的文字（状态面板/残留）都算命中。
        新判据：① 顶部必须有「等级N」（名牌存在）**且**
                ② 名牌文字**左边** 120px 内有 Z 模板命中（作者：Z 在名牌左边，两者一体）。
        Z 模板用全宽匹配会误命中 UI，所以只在名牌左侧那一小块找。
    """
    import re as _re

    from sr_od.app.div_uni.m7a_compat import auto

    # ★ 2026-11-29 12:1x 提速：先跑 125ms 的**模板**判名牌；模板说没有 ⇒ 直接 False，
    #   省掉 1.6s 的全屏 OCR（无怪时的常见情况）。名牌有没有 → Z 才有意义。
    try:
        if not _see_enemy_fast_or_ocr():
            return False
    except Exception as exc:                        # noqa: BLE001
        log.debug('_check_divergent_z 忽略异常', exc)
    try:
        auto.take_screenshot()
        auto.perform_ocr()
    except Exception:                        # noqa: BLE001
        return False
    pat = _re.compile(r"等级\s*\d+|Lv\.?\s*\d+")
    for b, (txt, _sc) in (auto.ocr_result or []):
        if not pat.search(txt or ""):
            continue
        try:
            tl, br = auto.calculate_text_position(b, False)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_check_divergent_z 跳过异常项', exc)
            continue
        if tl[1] > 0.22 * 1080:              # 只在顶部 22% 内算名牌
            continue
        # 名牌左侧一块：x 从 tl[0]-120 到 tl[0]，同高度
        x0 = max(0, tl[0] - 120)
        crop = (x0 / 1920.0, max(0.0, (tl[1] - 10) / 1080.0),
                120 / 1920.0, 40 / 1080.0)
        try:
            if auto.find_element(Z_TEMPLATE, "image", Z_THRESHOLD, crop=crop):
                log.info("Z 命中：名牌左侧 (%d,%d) 附近", tl[0], tl[1])
                return True
        except Exception as exc:                    # noqa: BLE001
            log.debug('_check_divergent_z 跳过异常项', exc)
            continue
    return False

#: 进新区域是否先"战术退出"归位（M7A 的做法；关掉只影响效率，不影响正确性）
ORIENT_ON_AREA_ENTRY = True
#: 一局内最多战术退出次数（M7A: max_position_reload = 6）
MAX_ORIENTATION_RELOAD = 6


def _orientation_reload(self) -> bool:
    """**进新区域的第一次**：先战术退出（暂离重进），让角色面向出口。

    ★ 2026-11-28 16:0x 对位 M7A `diver.py::portal_opening_days` 开头：

        if self.position_reloaded == 0 or deep > 0:
            self.close_and_exit(to_exit=False)     # 暂离但不结束对局
            self.position_reloaded += 1
            return

      它自己的注释：「通过暂离重进来重置角色站位，使角色面对下一层入口
      （懒得用 yolo 训练随意门的位置了）」。所以"角色为什么总背对出口"，
      M7A 是靠**重进**解决的，不是靠找门。
    """
    if not ORIENT_ON_AREA_ENTRY:
        return False
    # ★ 2026-11-28 19:4x 实机：刚做过闭环重置（已回到区域入口）⇒ **不要再归位**，
    #   否则用户看到的就是"刚进去又退出来"。
    if time.monotonic() - _last_reset_at < ORIENT_SKIP_AFTER_RESET:
        log.info("%.0f 秒内刚做过闭环重置（已回入口）⇒ 跳过归位",
                 time.monotonic() - _last_reset_at)
        return False
    # ★ 区域键去抖：原来直接用 OCR 原文（"（4/13）第一位面-首领" / "(4/13)第一" 都算新区域），
    #   标点抖动、截断都会误触发归位。改成"关卡号 + 已知区域类型关键词"。
    _k = _stage_key()
    if _k is None:
        return False
    _cur, _total, _plane, _station = _k
    _area_type = next((t for t in AREA_TYPES if t in (_station or "")), "")
    if not _area_type:
        # 区域名没读全 ⇒ 不据此归位（宁可不归位，也不要误暂离）
        return False
    key = f"{_cur}/{_total}|{_area_type}"
    # ★ 2026-11-29 12:0x 修（作者："为什么又重置位置"）：
    #   进程刚启动时 `_oriented_areas` 是空的 ⇒ 当前区域被当成"新区域" ⇒ 又归位一次。
    #   正确语义：**只有本进程内真的发生了区域变化**才归位；启动时的当前区域作为基线。
    done = getattr(self, "_oriented_areas", None)
    if done is None:
        done = set()
        done.add(key)                        # 基线：启动时的区域视为"已归位"
        self._oriented_areas = done
        log.info("启动基线区域 %r ⇒ 不做归位（作者可能已手动重置）", key)
        _decide("orient", area=key, baseline=True)
        return False
    if key in done:
        return False
    count = getattr(self, "_orientation_reloads", 0)
    if count >= MAX_ORIENTATION_RELOAD:
        return False
    done.add(key)
    self._orientation_reloads = count + 1
    log.info("新区域 %r ⇒ 战术退出归位（第 %d/%d 次）", key, count + 1, MAX_ORIENTATION_RELOAD)
    _decide("orient", area=key, n=count + 1)
    try:
        return _our_re_enter(self)
    except Exception as exc:                 # noqa: BLE001
        log.warning("战术退出归位失败：%s: %s", type(exc).__name__, exc)
        return False


#: ⚠️ 临时开关（作者 2026-11-29 11:4x 要求先屏蔽攻击以验证逻辑）。
#: False = **不点左键平A**（只走位/只观察）；要恢复攻击改成 True。
ATTACK_ENABLED = True


def _check_attack_enabled() -> bool:
    """攻击是否允许（唯一总闸）。作者 2026-11-29 要求先屏蔽攻击验证逻辑。

    ★ 2026-11-29 12:3x 审查发现3：原来开关只挡住了 `_battle_engage_by_z` 里的平A，
      而 `_approach_and_attack`（auto.mouse_click(960,540)）和巡逻（960,520）照旧点击
      ⇒ "屏蔽攻击"并没有真正生效。现在三条路径都过这一个闸门。
    """
    if not ATTACK_ENABLED:
        log.debug("ATTACK_ENABLED=False ⇒ 攻击被总闸拦下")
    return ATTACK_ENABLED



def _enemy_info_open() -> bool:
    """「敌方信息」面板是否开着（按 Z 弹出的那个）。

    ★ 2026-11-29 11:4x 实测：面板开着时——
        · 顶部 22% OCR 读到 '敌方信息'（被阶段行区域截到）
        · 阶段行读成 '敌方信息'（阶段键失效）
      所以必须先识别并关掉，否则会卡死（r63 就卡在这里）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        txt = auto.get_single_line_text(crop=(0.0, 0.0, 1.0, 0.25), max_retries=1) or ""
    except Exception:                        # noqa: BLE001
        return False
    return ("敌方信息" in txt) or ("敌人信息" in txt)


def _close_enemy_info() -> bool:
    """关掉「敌方信息」面板：先按 Z（切换），再 ESC，最后点左上角 X。"""
    from sr_od.app.div_uni.m7a_compat import auto

    if not _enemy_info_open():
        return True
    for act in ("z", "esc"):
        try:
            auto.press_key(act)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_close_enemy_info 跳过异常项', exc)
            continue
        time.sleep(0.6)
        if not _enemy_info_open():
            log.info("敌方信息面板已用 %s 关闭", act.upper())
            _decide("close_enemy_info", by=act, ok=True)
            return True
    # 兜底：点左上角 X（1920 空间约 (60, 30) ⇒ ×native_scale）
    try:
        k = _native_scale() or 1.0
        _sendinput_click(int(60 * k), int(30 * k))
        time.sleep(0.6)
    except Exception as exc:                        # noqa: BLE001
        log.debug('_close_enemy_info 忽略异常', exc)
    ok = not _enemy_info_open()
    _decide("close_enemy_info", by="click_x", ok=ok)
    return ok


def _probe_enemy_by_z() -> bool:
    """按一次 **Z** 看是否弹出敌人信息（作者 2026-11-29：有名牌时按 Z 可显示敌人信息）。

    ★ 用途：开怪前的"确认视野内有可攻击目标"闸门。
      `_see_enemy()` 可能因模板漏检为 False，但 Z 一旦弹出敌人信息面板，
      就说明前方**确实有敌人** ⇒ 值得贴近开怪。
      判定：按 Z 前后对比画面/读"敌人信息"类文字，出现即 True。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        before = _screen_sig()
        auto.get_single_line_text(crop=(0.0, 0.0, 1.0, 0.35), max_retries=1) or ""
    except Exception:                        # noqa: BLE001
        before, _txt0 = None, ""
    try:
        auto.press_key("z")
    except Exception:                        # noqa: BLE001
        return False
    time.sleep(0.6)
    try:
        auto.take_screenshot()
        after = _screen_sig()
        txt1 = auto.get_single_line_text(crop=(0.0, 0.0, 1.0, 0.35), max_retries=1) or ""
    except Exception:                        # noqa: BLE001
        return False
    # ★ 2026-11-29 12:0x 修 r67 实测的**恒真**bug（作者："没看到任何面板弹出，你就一直走过去了"）：
    #   原来 `changed > 0.25` 也算命中，可**走路本身就会让整屏剧烈变化**（实测差 4.31）
    #   ⇒ 探针几乎永远 True ⇒ 开怪闸门形同虚设。
    #   现在只认**文字**：顶部读到「敌方信息 / 敌人信息」才算弹出（这才是 Z 的真实效果）。
    hit = any(k in (txt1 or "") for k in ("敌方信息", "敌人信息"))
    before is not None and _sig_diff(before, after)
    ok = bool(hit)
    _decide("z_probe", text=txt1[:24], changed=round(float(_sig_diff(before, after)), 2) if before is not None else None, ok=ok)
    log.info("Z 探针：%s（text=%r changed=%s）", "有敌人" if ok else "无反应", txt1[:18],
             None if before is None else round(float(_sig_diff(before, after)), 2))
    # 无论结果如何都要把面板关掉（否则阶段行被挡、后续全乱）
    try:
        _close_enemy_info()
    except Exception as exc:                        # noqa: BLE001
        log.debug('_probe_enemy_by_z 忽略异常', exc)
    return ok


#: 战斗判定是否用「界面否决」（作者 2026-12-11 A）。置 0 可回退到只用文字判据。
#: 注意：detect_state() 内部不调用 _in_battle_now，不存在递归。
_BATTLE_VETO_BY_UI = True


#: ★ 2026-12-30（优化 8）：`_in_battle_now` 的**按帧**结果缓存（同一帧重复问不再 crop OCR ~1.3s/次）
_BATTLE_NOW_CACHE: dict = {"obj": None, "val": False}


def _in_battle_now() -> bool:
    """**是否正在战斗中** —— ★ 2026-12-30（优化 8）：按帧对象缓存结果。

    同一帧（`_frame_grab()` 的快照）重复问不再重做 crop OCR（~1.3s/次）：`_flow_step_once_raw` /
    `_battle_step` 开怪循环 / 别的判据一步里会问好几次。帧一换（动作后 `_obs_invalidate` ⇒
    `_OBS["bgr"]=None` ⇒ 下次 `_frame_grab()` 是新对象）自然重算；`_ocr_frame_norm` 被测试替换时
    **不缓存**（照旧现算，避免干扰注入 rows 的用例）。
    """
    if _ocr_frame_norm is not _OCR_FRAME_NORM_ORIG:
        return _in_battle_now_uncached()
    try:
        _obj = _frame_grab()
    except Exception:                              # noqa: BLE001
        return _in_battle_now_uncached()
    if _obj is not None and _BATTLE_NOW_CACHE["obj"] is _obj:
        return bool(_BATTLE_NOW_CACHE["val"])
    _val = _in_battle_now_uncached()
    if _obj is not None:
        _BATTLE_NOW_CACHE["obj"] = _obj
        _BATTLE_NOW_CACHE["val"] = _val
    return _val


def _battle_toggles_visible() -> bool:
    """战斗中才有的「自动战斗 / 二倍速」开关图标是否可见（on/off/slashed 都算；unknown 不算）。

    ★ 2026-12-31（作者「改」）：`_in_battle_now` 的**第二判据** —— HUD 文字（战技点/我方行动中）
      读不到时（阶段行残串/动画遮挡），只要开关图标还在 ⇒ 在战斗中。复用 battle_ui 的识别
      （唯一实现，不新写模板）。实机 01:19~01:34 连续 4 次「连续 8 次未进战」时日志都是
      自动战斗=on(1.00)（=开关图标在）却判没进战。
    """
    try:
        from sr_od.app.div_uni.m7a_port import battle_ui as _bui

        _st_a, _sc_a = _bui.auto_battle_state()
        if _st_a in ("on", "off"):
            return True
        _st_s, _sc_s = _bui.speed_state()
        return _st_s in ("on", "off", "slashed")
    except Exception as exc:                   # noqa: BLE001
        log.debug("战斗开关可见性判定失败：%s", exc)
        return False


def _in_battle_now_uncached() -> bool:
    """**是否正在战斗中**（作者 2026-12-01 要求：单步调试要能一眼看出在不在打）。

    判据：战斗 HUD 关键词出现在画面文字里（自动战斗/终结技/战技点/回合）。
    为什么不看阶段行：战斗中阶段行会被隐藏，『空阶段行』也可能是加载/过场，
    而战斗 HUD 词只在战斗中才出现。
    """
    # ★ 2026-12-16（作者：做 B）：只对战斗 HUD 所在的那块（右下 0.55~1.0 × 0.75~1.0）做 crop OCR。
    #   原来用全屏 OCR（实测 3.4~5.8s/次，`_flow_step_once_raw` 每步都调）；这块实测 ~1.3s，
    #   且能读到「我方行动中」(0.93,0.92)。`_ocr_frame_norm` 被替换（单测/仿真注入 rows）时照旧全屏。
    try:
        if _ocr_frame_norm is _OCR_FRAME_NORM_ORIG:
            _bgr_ib = _frame_grab()
            rows = _ocr_crop_rows(_bgr_ib, BATTLE_HUD_CROP) if _bgr_ib is not None else []
        else:
            rows = _ocr_frame_norm()
    except Exception:                                  # noqa: BLE001
        return False
    # 2026-12-01（作者裁定）：**只认「战技点」，且只认屏幕下方那条战斗 HUD**。
    #   理由（实测两条）：
    #     ① 「自动战斗」词不好（作者语）；「终结技」「回合」会出现在祝福/方程描述里
    #        （选祝福页写着"持续3回合" ⇒ 误判成战斗中）；
    #     ② 只去掉词还不够：祝福卡描述里就写着"回复1点战技点"（实测 rx=0.479 ry=0.580），
    #        照样误判。战斗里的「战技点」固定在**屏幕下沿** HUD，所以限定 ry ≥ 0.75。
    def _texts_in(box) -> str:
        x1, y1, x2, y2 = box
        return "|".join(t for (t, x, y) in rows
                         if x1 <= (x or 0.0) <= x2 and y1 <= (y or 0.0) <= y2)

    # ① 右下角锚点（最可靠：实测两帧 ±1px）
    txt_anchor = _texts_in(BATTLE_HUD_ANCHOR)
    _anchor_hit = ("我方行动中" in txt_anchor) or ("敌方行动中" in txt_anchor)
    res = None
    if not _anchor_hit:
        # ② 右下技能栏区：战技点（不再用整条底带，排除卡面描述）
        txt_skill = _texts_in(BATTLE_HUD_SKILL)
        res = _BATTLE_JUDGE.decide(txt_skill)
        if not res.value:
            # ★ 2026-12-30（优化 12）：**没有战斗 HUD 词 ⇒ 直接 False** —— 不必再做界面否决
            #   （detect_state 还要整帧 OCR + is_in_run ~1s+；开怪循环里绝大多数询问是"还没进战"）。
            # ★ 2026-12-31（作者「改」）：补**第二判据** —— 战斗中才有的「自动战斗/二倍速」开关图标可见
            #   ⇒ 算在战斗中（HUD 词读不到时；阶段行 OCR 残串的那些次就是这种）。仍要过界面否决。
            if _battle_toggles_visible():
                _ui2 = ""
                try:
                    from sr_od.app.div_uni.m7a_port import ui_flow as _F_bt

                    _ui2 = _F_bt.detect_state() if _BATTLE_VETO_BY_UI else ""
                except Exception:              # noqa: BLE001
                    _ui2 = ""
                if _ui2 in BATTLE_VETO_UI:
                    log.debug("战斗中判定（开关可见）被界面否决：界面=%s", _ui2)
                    return False
                log.info("战斗中判定 → True（HUD 词没读到，但战斗开关图标可见）")
                return True
            return False

    # ★ 2026-12-11（A）：**界面否决** —— 选卡/暂停/弹窗/选站点在场时，屏幕上会残留战斗字样
    #   （结算未完成），此时做「战斗中动作」是错的。只有出现战斗词时才需要问它。
    try:
        from sr_od.app.div_uni.m7a_port import ui_flow as _F
        _ui = _F.detect_state() if _BATTLE_VETO_BY_UI else ""
    except Exception:                                  # noqa: BLE001
        _ui = ""
    if _ui in BATTLE_VETO_UI:
        log.debug("战斗中判定：界面=%s ∈ 否决集合 ⇒ False", _ui)
        return False
    if res is not None and res.changed:
        log.info("战斗中判定 → %s（判据=%s 否决=%s）", res.value, res.cue, res.veto)
    return True if _anchor_hit else res.value


#: 战斗判据表（作者 2026-12-01 定「战技点」，2026-12-10 补「行动中」）。
#: **加判据 = 加一行**；`veto` 是否决表（这些界面在场 ⇒ 一定不在战斗）。
#: 战斗 HUD 的**右下角锚点区**（归一化 xyxy）。实测两帧「我方行动中」都在 (0.925,0.92)±1px：
#:   终结技帧 x=1776 y=997；divuni_guided/041129 x=1777 y=995。
#: 用小块而非整条底带 —— 卡面描述里的「战技点/回合」实测在 y≈0.55（屏幕中部）。
BATTLE_HUD_ANCHOR = (0.85, 0.85, 1.0, 1.0)

#: 「战技点」允许的右下区域（技能栏附近，比锚点稍宽）。
BATTLE_HUD_SKILL = (0.55, 0.75, 1.0, 1.0)

#: ★ 2026-12-16：`_in_battle_now` 的 crop OCR 区域 = ANCHOR ∪ SKILL（xyxy (0.55,0.75)-(1.0,1.0)）。
BATTLE_HUD_CROP = (0.55, 0.75, 0.45, 0.25)

#: 这些界面在场时**一律不算战斗中**（选卡/暂停/弹窗/选站点）—— 用既有 detect_state 定。
BATTLE_VETO_UI = ("choice", "choice_detail", "pause", "popup_close", "station")

BATTLE_CUES = CueSet(
    "battle",
    positive=(
        ("skill_point", ("战技点",)),                    # 充分条件（2026-12-01 裁定）
        ("turn_action", ("我方行动中", "敌方行动中")),      # 终结技过场期间仍显示
        # ★ 2026-12-21（作者裁定，run40 实机）：我方回合等待输入时，HUD 只有技能类型标签
        #   （「单攻」「防御」…）与战技点数字，**没有「战技点」文字** → 原判据返回 False
        #   （anim_1501 那帧；实机在 4/13 首领战斗里整局被当成"无阶段行"）。
        #   167 帧非战斗抽样（choice/事件/随机）HUD 区 0 命中（debug/battle_cue_scan.json）。
        ("hud_skill_type", ("单攻", "群攻", "扩散", "防御", "强化", "回复")),
    ),
    veto=(
        ("pause_panel", ("结束并结算", "差分宇宙·周期演算")),
        ("hub", ("开始游戏", "乐园漫记")),
    ),
)

#: 战斗中判定器：结论翻转需连续 2 次或持续 1.0 秒（治终结技动画那种瞬时消失）
_BATTLE_JUDGE = StateJudge(BATTLE_CUES, hold_frames=2, hold_seconds=1.0)


def _log_battle_toggles(tag: str = "") -> str:
    """记一行战斗右上角开关状态（**只读，不点按钮**）。

    作者 2026-12-12：自动战斗/倍速默认记住开关；但**主线剧情战斗**会强制
    「手动 + 一倍速」，打完不恢复 ⇒ 之后需要手动点开。
    本期只确认「黄色=开」；不是黄就记 unknown，**绝不盲点**（右上角旁边是敌方名牌）。
    """
    try:
        from sr_od.app.div_uni.m7a_port import battle_ui as _bui

        txt = _bui.describe()
        log.info("战斗开关%s：%s", ("（" + tag + "）") if tag else "", txt)
        return txt
    except Exception as exc:                    # noqa: BLE001
        log.debug("战斗开关识别失败：%s", exc)
        return ""


#: 战斗右上角两个开关的归一化点击中心（= `battle_ui.BATTLE_BTN_ROIS` 的中心）
_BATTLE_TOGGLE_CENTERS = (("auto", 0.9225, 0.06), ("speed", 0.865, 0.06))


def _ensure_battle_toggles(tag: str = "") -> str:
    """战斗中把右上角「自动战斗 / 二倍速」点到开（作者 2026-12-21）。

    · 只对识别为 ``off`` 的开关点一次；``slashed``（灰+斜杠＝不可调）与 ``unknown`` 一律不点；
    · 点后轮询重读（≤2s）确认；本函数只报结论，不改调用方的分支走向。
    """
    from sr_od.app.div_uni.m7a_port import battle_ui as _bui

    notes = []
    for key, rx, ry in _BATTLE_TOGGLE_CENTERS:
        _lab = "自动" if key == "auto" else "二倍速"
        try:
            _fn = _bui.auto_battle_state if key == "auto" else _bui.speed_state
            _st, _sc = _fn()
            if _st != "off":
                notes.append("%s=%s" % (_lab, _st))
                continue
            # ★ 2026-12-22（run52 实机 ×2）：**点击前重新确认还在战斗** —— 步首快照是战斗帧，
            #   到读开关时画面可能已切到「选择祝福/奇迹」页：(0.865,0.06) 正好点中「查看祝福与方程」
            #   ⇒ 展开「拥有祝福/方程」浮层 ⇒ 旧版 unknown 卡 165s 强制重置。
            _obs_invalidate()
            if not _in_battle_now():
                log.info("战斗开关（%s）：%s=off 但现在不在战斗中 ⇒ 不点（可能已切页）",
                         tag or "-", _lab)
                notes.append("%s off 但已不在战斗" % _lab)
                continue
            _send_click_norm(rx, ry)
            _st2, _sc2 = _st, _sc
            for _ in range(8):
                time.sleep(0.25)
                _st2, _sc2 = _fn()
                if _st2 != "off":
                    break
            log.info("战斗开关（%s）：%s=off（%.2f）⇒ 点 (%.3f,%.2f) ⇒ 现在 %s（%.2f）",
                     tag or "-", _lab, _sc, rx, ry, _st2, _sc2)
            notes.append("%s off→点→%s" % (_lab, _st2))
        except Exception as exc:              # noqa: BLE001
            log.debug("战斗开关点击失败（%s）：%s", _lab, exc)
            notes.append("%s 异常" % _lab)
    return "；".join(notes)


def _battle_now_from_texts(bottom_text: str) -> bool:
    """底部 HUD 文字 → 是否在战斗中（**单帧语义**，不做时序滞回；测试用）。

    作者 2026-12-10 裁定：把「战技点」从**唯一判据**降为**充分条件**——
      出现 ⇒ 一定在战斗；不出现**不代表**不在战斗（终结技过场期间普攻/战技被隐藏）。
    判据本身搬进了表 `BATTLE_CUES`（见 m7a_port/cues.py），此函数只做单帧求值。
    """
    return _BATTLE_JUDGE.resolve(bottom_text).value


#: 看见过敌人之后，「小步贴近 + 左键平A」最多连续打这么多次（2026-12-17 作者：别逐轮重探）
_ATTACK_TRIES = 8


def _battle_step(max_walk: float = 3.0, door_now=None) -> str:
    """**一轮**开怪（`_battle_engage_by_z` 的单步版，作者 2026-12-01 裁定 B）。

    与长动作版的区别：只走一轮（≤3 秒）就返回，让作者能逐步核对。

    一轮的内部顺序（★ 2026-12-17 改判据后）：
      0) **门已睁眼（清完）⇒ 不走位**，交回走门分支
         （「本区还有没有怪」= 战斗区 + 门没睁眼；**不是**「此刻看得见名牌」）
      1) 按住 W 前进，最多 `max_walk` 秒；期间名牌模板命中就停（Z 探针作辅证）
      2) 松键后仍未见 ⇒ `_see_enemy()` / `_probe_enemy_by_z()` 再确认；
         仍没有 ⇒ **不判「本区无敌人」**（门没睁眼 ⇒ 怪还在），只是本轮没看见，下一轮继续走
      3) 见到过 ⇒ 连续「光标归中 + 左键 → 等 0.8s 读阶段行」最多 `_ATTACK_TRIES` 次；
         未进战则每次 W 0.3s 贴近（循环内**不重检**名牌/Z）
    :return: 人话结论（写进 丙 作）
    """
    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import move_policy as _mp

    if not _mp.move_allowed("approach_enemy"):
        return "开怪被策略拒绝（approach_enemy 未允许）"
    try:
        if _screen_kind() == "settle_report":
            return "界面=settle_report（结算报告页）⇒ 交回主循环收尾"
    except Exception:                            # noqa: BLE001
        pass
    if _in_battle_now():
        try:
            _ensure_battle_toggles("已在战斗")      # ★ 2026-12-21：战斗中确保自动/二倍速开
        except Exception as exc:               # noqa: BLE001
            log.debug("确保战斗开关忽略异常：%s", exc)
        return "已在战斗中（本轮不动作）"

    # ★ 2026-12-01（作者裁定）：**首次进本战斗区允许盲走一轮**。
    #   作者原话：「刚刚进入战斗类区域确实需要盲走一段来找怪」——
    #   刚进区时怪本来就在视野外，若一上来就"先探再走"必然探不到 ⇒ 永远不走 ⇒ 卡死（实测第 1 步就是这样）。
    #   规则（作者定：盲走**只一轮**，3 秒足够走一段距离）：
    #     · 本区**首次**进来 ⇒ 直接盲走一轮（3s），不要求先看到怪
    #     · 本区已经尝试过开怪 ⇒ 先探再走（没探到就不走，避免清完还到处乱走）
    #     · 门态 open（已清完）⇒ 一步都不走
    try:
        _area_key_now = _current_area_key()
    except Exception:                            # noqa: BLE001
        _area_key_now = ""
    # ★ 2026-12-15：**口径统一** —— 顺序守卫用 `_ENGAGE_TRIED_AREAS | _load_engage_tried()`
    #   （2846 附近），这里原来只看**内存**集 ⇒ 新进程启动后内存是空集，同一个已尝试过
    #   开怪的区又被当「首次进区」⇒ 直接盲走 3 秒（人正对锁着的门，怪在背后）⇒ 判「本区无敌人」
    #   并**落盘** no_target（实机 2026-12-15 20:18:40 run8 flow#1）。
    if door_now is None:
        _door_now, _ = _door_lock_state(bgr=_frame_grab())
    else:
        # ★ 2026-12-31（优化②，作者）：flow 本步开头已在 `_door_state_stable()` 算过门态 ⇒ 复用，
        #   不再做第二遍门检测（实测 flow#19 01:17:07 这里又跑一次：~4.4 s/战斗步）。
        _door_now = door_now
    if _door_now == "open":
        return "门已睁眼（本区已清完）⇒ 不走位找怪，交给走门分支"
    # ★ 2026-12-22（作者裁 A+C 的 C）：**刚见过睁眼门**（上一步门态=open，漏检兜底）⇒ 不盲走。
    #   run54 13:38:48 睁眼门宽 581 转向 ⇒ 下一步漏检 ⇒ 门态 unknown ⇒ 盲走 3s 离门 ⇒ 8 步 ⇒ 强制重置。
    #   原地重判（不动作）最多 `_DOOR_SEEN_OPEN_HOLD` 步，超了照旧盲走（预算写死，防死循环）。
    if _door_seen_recently():
        return (f"刚见过睁眼门（≤{_DOOR_SEEN_OPEN_HOLD} 步内门态=open）⇒ 本轮不盲走找怪，"
                "交回主循环原地重判门态（漏检兜底，非『本区无门』）")
    _ENGAGE_TRIED_AREAS.add(_area_key_now)
    _ENGAGE_TRIED_AREAS.update(_load_engage_tried())  # 不许用 |=（会变局部变量）
    _save_engage_tried(_ENGAGE_TRIED_AREAS)

    key0 = _stage_key_frame()
    saw = False
    # ★★ 2026-12-17（作者 20:0x 裁定 —— 改判据，不加补丁）：
    #   「本区还有没有怪」的判据 = **本区是战斗类 且 门没睁眼（没清完）**（上面已按门态早退），
    #   不是「此刻看得见名牌」—— 名牌只取决于镜头/距离，人走过头就不见了，
    #   而「看不见」≠「没有」（absence of evidence ≠ evidence of absence）。
    #   旧闸门「已试过开怪 ⇒ 先探再走；探不到就 本轮不走位」正是死锁根源
    #   （run24 4/13 首领区：两步走过头 ⇒ 名牌消失 ⇒ 永不动作 ⇒ 8 步卡住 ⇒ 重置后 boss 在背后 ⇒ 再死）。
    #   ⇒ 删掉闸门：门没睁眼就允许小步走位找怪；看见过名牌的（saw）下面直接连打不重检。
    try:
        auto.press_key_down("w")
        t0 = time.monotonic()
        _z_next = t0 + 1.2
        while time.monotonic() - t0 < max_walk:
            # 首次进区：即使暂时没看到怪也走满一轮（作者：刚进区怪在视野外，必须盲走一段）
            if _see_enemy_fast():
                saw = True
                break
            if time.monotonic() >= _z_next:
                _z_next = time.monotonic() + 1.2
                try:
                    auto.press_key("z")
                except Exception:                      # noqa: BLE001
                    pass
                time.sleep(0.35)
                if _enemy_info_open():
                    saw = True
                    # ★ 2026-12-22（作者实机：关掉 Z 面板后又往前冲了一段、走过怪）：
                    #   **先松开 W 再关面板** —— `_close_enemy_info` 要按 z/esc 各睡 0.6s + 两次 OCR
                    #   （2~4 s），这期间还按着 W ⇒ 面板一关人就继续向前冲。
                    #   松开后，关完面板的第一个动作就是下面开怪循环的「攻击 → 小步 → 攻击…」。
                    try:
                        auto.press_key_up("w")
                    except Exception as exc:              # noqa: BLE001
                        log.debug("关 Z 面板前松 W 失败：%s", exc)
                    _close_enemy_info()
                    break
            time.sleep(0.1)
    finally:
        try:
            auto.press_key_up("w")
        except Exception:                              # noqa: BLE001
            pass

    if not saw and not _see_enemy():
        if _probe_enemy_by_z():
            saw = True
        else:
            # ★ 2026-12-17（同上，判据改对）：门还没睁眼 ⇒ 本区没清完 ⇒ 怪还在。
            #   旧实现这里落 `_ENGAGE_NO_TARGET_AREAS`「判定本区无敌人」⇒ 流程让位去搜门
            #   ⇒ 战斗区永远不开怪。现在**不落“无敌人”**，只是这一轮 3s 没看见 ⇒ 下一轮继续走位找。
            return (f"本轮走位（{max_walk:.1f}s）未见到敌人，但门还没睁眼 ⇒ 本区未清完，"
                    "下一轮继续走位找怪（不判“本区无敌人”）")
    _revoke_no_target(_area_key_now)      # ★ 2026-12-15：看见敌人 ⇒ 之前记的「本区无敌人」作废
    if not _check_attack_enabled():
        return "确认有敌人，但 ATTACK_ENABLED=False ⇒ 跳过平A"
    # ★ 2026-12-17（作者 19:5x 指示）：**既然看见怪物铭牌了，说明确实有怪，就别浪费时间反复检验了，
    #   直接小步走 + 平A 反复多次**（作者：在怪物周围按攻击键会自动索敌方向）。
    #   run24 4/13 首领区死循环的根源：旧实现每轮只平A 1 次再 W 0.4s 就 return ⇒ 下一轮又要
    #   「先探再走」重新看见名牌才动 ⇒ 人走过去/boss 出视野 ⇒ 探针全空 ⇒ 「本轮不走位」
    #   → 8 步卡住 → 强制重置 → 重置后人在门边、boss 在背后（帧 0418_184852.jpg）⇒ 还是探不到。
    #   现在：看见过敌人 ⇒ 循环内不再重探，直接「左键 → 等 0.8s 读阶段行 → 小步(0.3s W)」×_ATTACK_TRIES。
    #   ★ 2026-12-22（作者实机）：这是**攻击先手** —— 关 Z 面板后第一个动作就是「攻击」，
    #     然后才是小步；关面板前先松开 W（见上面的 Z 分支），免得关完面板又冲一段走过怪。
    _tries = 0
    for _tries in range(1, _ATTACK_TRIES + 1):
        # ★ 2026-12-22（run52 07:12 实录；待办「开怪前先 _in_battle_now」）：**每次平A 前先问是不是已经在打**。
        #   战斗里阶段行常读成残串（'1/3'/'2/3'）⇒ `_stage_key()`=None ⇒ 旧判据只能靠点后那一次
        #   `_in_battle_now()`；而 HUD 裁区里的『我方行动中』/『战技点』不是每帧都读得到
        #   ⇒ 旧版白点 8 次「小步+平A」（run52 07:12:06→07:12:46 ≈40 s）。点前多问一次，HUD 一出现就收手。
        if _in_battle_now():
            _log_battle_toggles("进战")
            return (f"开怪成功：第 {_tries} 次「贴近+平A」前已确认在战斗中"
                    f"（阶段行 {key0!r} → {_stage_text()!r}）")
        try:
            _park_cursor_mid()
        except Exception:                              # noqa: BLE001
            pass
        time.sleep(0.1)
        _left_click()
        # ★ 2026-12-30（优化 13，作者「做1和2」）：点后等待 0.8 → 0.5 s（进战 HUD 多数在 0.5 s 内出；
        #   太快可能读到点之前的阶段行 ⇒ 0.5 留余量）
        time.sleep(0.5)
        k = _stage_key_frame()
        _in_bt = _entered_battle(key0, k)
        if not _in_bt and k is not None and _in_battle_now():
            # k==key0（阶段行还读得到、没变）也可能已经在打（自动战斗 HUD）：补一次 HUD 判据。
            # k is None 时 `_entered_battle` 已问过 `_in_battle_now`，这里不再重复问（避免同帧两次把滞回直接顶翻）。
            _in_bt = True
        if _in_bt:
            _log_battle_toggles("进战")
            return f"开怪成功：第 {_tries} 次「贴近+平A」（阶段行 {key0!r} → {_stage_text()!r}）"
        # ★ 2026-12-30（优化 15 / A2，作者「ab都做」）：**战斗可能 2~4 秒就打完** ⇒ 检查时画面可能已是
        #   「获得祝福 / 奖励 / 选择」页（阶段行读不到 k=None，而 `_in_battle_now()` 读不到 HUD 词）。
        #   现场 14:07:4x（11/13）：14:07:42 还在场、14:07:50 已是「获得祝福」页 ⇒ 旧逻辑继续点/走了 8 次
        #   （把奖励页点掉、白记 8 次未进战）。现在：k is None 且没判进战时，问一下界面是不是变了 ——
        #   变了就**停止开怪、把画面交回主循环**（主循环本来就会点掉「点击空白处关闭」这类面板）。
        if k is None:
            try:
                from sr_od.app.div_uni.m7a_port import ui_flow as _UF_bt

                _st_bt = _UF_bt.detect_state()
            except Exception:                      # noqa: BLE001
                _st_bt = ""
            if _st_bt and _st_bt not in ("in_run", "unknown"):
                _log_battle_toggles("界面已变")
                return (f"开怪第 {_tries} 次后阶段行读不到（界面={_st_bt}）⇒ 战斗已结束/画面已变，"
                        f"停止开怪交回主循环处理")
        auto.press_key_down("w")
        # ★ 2026-12-30（优化 13，作者「做1和2」）：贴近步长 0.3 → 0.45 s（每次尝试走得更近，少点几次平A；
        #   0.45 留余量防走过头）
        time.sleep(0.45)
        auto.press_key_up("w")
        time.sleep(0.1)
    _log_battle_toggles("平A未进战")
    return f"确认有敌人 ⇒ 连续 {_tries} 次「小步+平A」仍未进战 ⇒ 交回主循环（下一轮再探）"


def _battle_engage_by_z(self, max_seconds: float = 60.0) -> bool:
    # 顺序守卫用：进入开怪即视为"本区域已尝试开怪"
    try:
        _ENGAGE_TRIED_AREAS.add(_current_area_key())
        _ENGAGE_TRIED_AREAS.update(_load_engage_tried())   # 不许用 |=（会变局部变量）
        _save_engage_tried(_ENGAGE_TRIED_AREAS)
    except Exception:                        # noqa: BLE001
        pass
    """照 M7A 开怪：直走找「Z」→ 再贴近 1.5 秒 → 左键平 A 两下。

    对位源码（diver.py:1118~1147）：

        keyDown('w'); 0.2s; keyDown('shift')
        while 3s: 若 check("divergent/z") 命中: break
        sleep(1.5)                     # 精英感应距离远，再贴近
        keyUp('w'); keyUp('shift')
        pyautogui.click(); sleep(1); pyautogui.click()

    返回 True 表示"确认进入战斗"（阶段行消失）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    key0 = _stage_key()
    started = time.monotonic()
    saw_z = False
    try:
        for round_i in range(6):
            if time.monotonic() - started > max_seconds:
                break
            auto.press_key_down("w")
            # 2026-11-29 13:0x（作者：一直往前走没有任何停顿）：**不冲刺** ——
            #   冲刺 3 秒约跑十几米，而一次名牌 OCR 要 0.4~1.6 秒，检测追不上移动速度。
            #   M7A 的 forward_until 也只按 W（见 docstring 对位源码）。
            t0 = time.monotonic()
            _z_next = time.monotonic() + 2.0          # 周期性按 Z（作者 2026-11-29 11:5x）
            _z_periodic = False
            while time.monotonic() - t0 < 3.0:
                # 2026-11-29 13:0x：**先查名牌**（125ms 模板），命中就立刻松键停下。
                #   原来只靠 _check_divergent_z()（OCR+模板 1~2 秒），3 秒窗口只能查 1~2 次。
                if _see_enemy_fast():
                    saw_z = True
                    log.info("走位中看到敌人名牌（模板 9ms）⇒ 立刻停下（第 %d 轮）", round_i + 1)
                    _decide("engage_see_enemy", round=round_i + 1)
                    break
                # 2026-11-29 13:2x：删掉 _check_divergent_z()（它会走 OCR 路径），
                #   名牌模板 9ms 已覆盖"有目标"这个语义。
                pass
                if time.monotonic() >= _z_next:
                    _z_next = time.monotonic() + 1.2
                    # ★ 2026-11-29 11:5x 修"不动"：原来每次按 Z 后都做一次 OCR 面板检测
                    #   （≈1.2s）⇒ 3 秒的走位窗口几乎全被 OCR 吃掉，人物几乎不前进。
                    #   改成**先比像素差**（≈2ms），变化明显才 OCR 确认。
                    _sig_before = _screen_sig()
                    try:
                        auto.press_key("z")
                    except Exception as exc:                    # noqa: BLE001
                        log.debug('_battle_engage_by_z 忽略异常', exc)
                    time.sleep(0.45)
                    # 2026-11-29 12:3x 审查发现2：走路本身让整屏差 4.31 ⇒ 这个像素门恒真、
                    #   等同于没有节流、还白付一次 _screen_sig。直接用语义判据。
                    if _enemy_info_open():
                        log.info("走位中按 Z 弹出「敌方信息」⇒ 确认有敌人，停止周期按")
                        _decide("z_periodic", round=round_i + 1, hit=True)
                        saw_z = True
                        _z_periodic = True
                        # ★ 2026-12-22（作者实机：关掉 Z 面板后还往前冲了一段）：
                        #   **先松开 W（和 shift）再关面板** —— 关面板要 2~4 s（z/esc 各睡 0.6s + OCR），
                        #   期间按着 W 面板一关就会继续冲，容易走过怪。
                        try:
                            auto.press_key_up("w")
                            auto.press_key_up("shift")
                        except Exception as exc:              # noqa: BLE001
                            log.debug("关 Z 面板前松 W 失败：%s", exc)
                        _close_enemy_info()              # 关掉面板，保持能看名牌
                        break
                time.sleep(0.1)
            # 2026-11-29 13:0x：**只在真的看到目标时**才贴近 1.5 秒。
            #   原来无条件贴 2 秒 ⇒ 每轮 3+2=5 秒高速位移，看起来"一直往前走没有停顿"。
            # ★ 2026-11-29 13:5x（作者实测：走到怪身侧才攻击）：
            #   原来检测到名牌后**仍固定前进 1.5 秒**（走速约 2.5m/s ⇒ 再走 3~4 米），
            #   正好走到怪物侧面才出手。现在**看到就停、立刻攻击**，
            #   没进战才由下面的"攻击-前进"循环一小步一小步逼近。
            auto.press_key_up("w")
            auto.press_key_up("shift")
            # ★ 2026-11-28 23:3x（作者：所有怪必打；r46 实测 Z=False 空按 9 次、一分钟没伤到怪）：
            #   **没看到 Z 就不许盲目平A** —— 先确认"敌人在视野里"(_see_enemy) 或 Z 命中，
            #   两者都没有就说明根本没走到怪跟前（被挡/走错方向），这一轮直接跳过，
            #   由上层"朝名牌走"重新定位。绝不把"空点两下"当成开怪。
            if not saw_z and not _see_enemy():
                if _probe_enemy_by_z():
                    # ★ 2026-11-29 11:4x 修 r64 实测 bug：探针 True 却仍然 skip=no_target
                    #   （_decide/continue 写在 if/else 之外 ⇒ 无条件跳过）⇒ 现在 True 就置 saw_z，走攻击段
                    log.info("开怪第 %d 轮：Z 探针确认有敌人 ⇒ 继续贴近", round_i + 1)
                    saw_z = True
                else:
                    log.info("开怪第 %d 轮：既无 Z 也无敌人名牌、Z 探针也没反应 ⇒ 不空按，回头找怪", round_i + 1)
                    _decide("engage", z=saw_z, round=round_i + 1, skip="no_target")
                    time.sleep(0.5)
                    continue
            log.info("开怪：Z=%s 名牌=%s ⇒ 平 A 两次（第 %d 轮）", saw_z, _see_enemy_fast(), round_i + 1)
            _decide("engage", z=saw_z, round=round_i + 1)
            if not _check_attack_enabled():
                log.info("⚠ ATTACK_ENABLED=False ⇒ 跳过平A（验证逻辑模式）")
                _decide("engage", z=saw_z, round=round_i + 1, attack="skipped")
                continue
            # 左键平 A（先把光标挪到画面中部，避免点到 UI）
            # 2026-11-29 14:2x（作者：差分宇宙的怪站着不动；攻击距离因角色而异）：
            #   攻击 → 小幅前进 → 再攻击，最多 10 步（约 4 米）。
            for _ in range(10):
                # ★ 2026-12-22：平A 前先问是不是已经在打（同 `_battle_step`：阶段行残串 '1/3' 时
                #   `_entered_battle` 只能靠 HUD 复核，而 HUD 不是每帧都读得到 ⇒ 会白点到 10 次）。
                if _in_battle_now():
                    log.info("开怪成功：平A 前已确认在战斗中（阶段行 %r → %r）", key0, _stage_text())
                    _log_battle_toggles("进战")
                    return True
                _park_cursor_mid()
                time.sleep(0.1)
                _left_click()
                time.sleep(0.5)
                k = _stage_key()
                # ★ 2026-11-28 16:1x 实机误报：进战瞬间阶段行从 None 变 ''，原来 `k is None` 就判成功
                #   （日志 '阶段行变化（None → \'\'）'）⇒ 平A没打中也以为开怪了。
                #   正确语义：**之前必须看得到阶段行**，之后『消失』或『内容变了』才算进战。
                if _entered_battle(key0, k) or (k is not None and _in_battle_now()):
                    log.info("开怪成功：阶段行变化（%r → %r）", key0, _stage_text())
                    _log_battle_toggles("进战")
                    return True
                # 没进战 ⇒ 朝目标再走**一小步**（0.4s≈1米）后重试，
                # 而不是像以前那样先盲冲 1.5 秒（会冲过头到怪侧面/背后）。
                auto.press_key_down("w")
                time.sleep(0.4)
                auto.press_key_up("w")
                time.sleep(0.1)
            # 攻击+前进 10 步仍未进战 ⇒ 重置位置重来（作者 2026-11-29 选 a）
            log.warning("开怪：攻击+前进 10 步仍未进战 ⇒ 重置位置重来")
            _decide("engage", z=saw_z, round=round_i + 1, result="reset_after_no_battle")
            try:
                _reset_position_closed(timeout=90.0)
            except Exception as exc:             # noqa: BLE001
                log.warning("开怪后重置位置失败：%s: %s", type(exc).__name__, exc)
            break
    finally:
        auto.press_key_up("w")
        auto.press_key_up("shift")
    _receipt({"kind": "engage", "stage": key0}, "walk 3s + 1.5s + click x2",
             {"stage_after": _stage_text()}, "blocked")
    return False


def _left_click() -> None:
    """在当前光标处左键单击（= M7A 的 pyautogui.click()，即游戏内普通攻击）。"""
    _obs_invalidate()          # ★ P1：发过输入 ⇒ 观测快照作废（动作后必须重抓）
    try:
        from sr_od.app.div_uni.m7a_port.asud import _io
        _io.click()
    except Exception as exc:                        # noqa: BLE001
        log.debug('_left_click 忽略异常', exc)


def _our_battle_stage(self):
    """战斗区处理（替换 M7A 版）。定案版（2026-11-24 晚）。

    演进（每版都来自实机）：
      v1 直走 3 秒找名牌 → 撞墙即失效
      v2 四方向扫场 → 横移不改朝向 ⇒ 看不到侧后方敌人
      v3 转身扫描 + 边走边打 → 实机 21:30 / 12:47 两次成功（第 1~3 步就进战斗）
      v4 加"撞墙转身"与"连续前进+F 轮询"
      v5（本版）清完的区域**既没敌人也没门也没事件**（18:06 取证：4 个朝向全空），
         说明目标不在搜索半径内 ⇒ 改为**统一过门链**（找不到就重置，不再漫游）：
         一段段走 + 每段转 90°（左右交替），途中遇到门/敌人/F/阶段推进立刻处理。
    """
    # ★ 2026-12-21（run52）：结算报告页不是「战斗区」——看到它就交回主循环（check_click_return 收尾）
    try:
        if _screen_kind() == "settle_report":
            log.info("战斗区：界面=settle_report（结算报告页）⇒ 不处理，交回主循环收尾")
            return
    except Exception:                            # noqa: BLE001
        pass
    before = _stage_text()
    log.info("战斗区开始处理（阶段=%r）", before)

    # ★★ 进这个区域的第一次先"战术退出"归位（M7A 的做法，让角色面向出口）
    if _orientation_reload(self):
        before = _stage_text() or before

    # ★★ 2026-11-29 13:2x 修正顺序（作者两次实测"一直往前走、从怪旁边插肩而过"）：
    #   原来**先直走 8 秒找门**再开怪 ⇒ 那 8 秒就是 r70/r71 里 7.1s→15s 的静默期，
    #   而名牌在帧 14~25 出现过 12 帧（0.93~0.94）⇒ 人是在找门途中走过去把怪漏掉的。
    #   现行顺序（作者规则：**所有怪必打**）：归位 → **开怪** → 打完 → 才去找门。

    # ★★ 2026-11-28 15:5x **M7A 的开怪方式**：不看怪物，直接"直走找 Z + 平 A×2"。
    #   原来的 enemy.png 顶部名牌判据保留在后面做兜底。
    # ★ 2026-11-29 14:3x（作者：首领区只有一个怪，就是首领，打完就可以去开门）：
    #   打完首领后状态机会**再次**进入战斗区分支，原来会重新"找怪 6 轮"（约 50 秒空转），
    #   表现出来就是"清完场还在乱走"。现在用 _cleared_area 记住已清场的区域，直接找门。
    _cleared = _is_area_cleared(_cleared_key_of(_stage_key()))
    if _cleared:
        log.info("本区域已清场（首领已击败）⇒ 直接找门，不再开怪")
        _decide("battle_stage", phase="cleared_skip_engage")
    try:
        if (not _cleared) and _battle_engage_by_z(self):
            _done = _wait_battle_end(self)
            _dismiss_panels(self, max_seconds=25.0)
            if not _done:
                log.info("战斗未确认打完 ⇒ 继续清怪，不走向门")
                time.sleep(1.0)
                return
            log.info("战斗结束 ⇒ 走向随意门")
            _mark_area_cleared(_cleared_key_of(_stage_key()))   # 登记清场（内存+落盘），重启也不丢
            if _ours_advance_after_battle(self, before):
                return
            if _screen_kind() == "settle_report":   # ★ 2026-12-22（run53）：过门链终态=SETTLE_REPORT
                log.info("战斗区：过门链终态=SETTLE_REPORT（结算报告页）⇒ 停手，交回主循环收尾")
                return
            before = _stage_text() or before
    except Exception as exc:                 # noqa: BLE001
        log.warning("开怪（Z 模板）异常：%s: %s", type(exc).__name__, exc)

    # ①b 开怪已向前盲走 20 秒（作者定的预算）仍没看到任何名牌
    #    ⇒ 判定"本区没有活怪"，登记清场，随后**只做转圈找门**（不漫游、不盲走找门）。
    if not _cleared:
        log.info("开怪：已盲走 %.0f 秒仍无名牌 ⇒ 判定本区无活怪（清场）", 20.0)
        _decide("battle_stage", phase="cleared_by_walk_budget")
        _mark_area_cleared(_cleared_key_of(_stage_key()))
    _door_term1 = _exit_door_strict()
    if _door_term1 == "EXIT_PASSED":   # ★ 必须比字符串（"BLOCKED" 也 truthy）
        return
    if _door_term1 == "SETTLE_REPORT":
        # ★ 2026-12-22（run53）：过门链上一批新增终态 SETTLE_REPORT 时，这里只认 EXIT_PASSED
        #   ⇒ 结算页被当「找不到门」继续走 battle 环(150s)/M7A 路线/环视 ⇒ 原地空转 24 分钟。
        log.info("战斗区：过门链终态=SETTLE_REPORT（结算报告页）⇒ 停手，交回主循环收尾")
        return

    # ① 兜底：当前朝向就看到敌人名牌 ⇒ 边走边打
    #   2026-11-29 14:4x（作者：打怪区的怪**一定在初始位置正前方**，非必要不转视角）：
    #   去掉 _scan_enemy_by_turning() —— 战斗区不靠转圈找怪。
    if _see_enemy():
        log.info("看到敌人名牌 ⇒ 朝该方向边走边打")
        if _approach_and_attack(self, max_steps=10):
            _done = _wait_battle_end(self)
            _dismiss_panels(self, max_seconds=25.0)   # 选祝福等模态界面先处理掉
            if not _done:
                log.info("战斗未确认打完 ⇒ 继续清怪，不走向门")
                time.sleep(1.0)
                return
            log.info("战斗结束 ⇒ 走向随意门")
            _mark_area_cleared(_cleared_key_of(_stage_key()))   # 登记清场（内存+落盘），重启也不丢
            if _ours_advance_after_battle(self, before):
                return
            if _screen_kind() == "settle_report":   # ★ 2026-12-22（run53）：过门链终态=SETTLE_REPORT
                log.info("战斗区：过门链终态=SETTLE_REPORT（结算报告页）⇒ 停手，交回主循环收尾")
                return
            before = _stage_text() or before

    # ①.55 ★ 2026-11-28 18:5x（照 M7A `forward_until` 的第一性原理）：
    #      **先直走 + 一见 F 提示就按**，而不是先去"找门"。
    #      M7A 全程不做门的视觉识别：按住 W 一路走，`check_f(check_text=0)` 出现任何提示就按，
    #      所以它从不关心"门在画面哪个位置"。实机 4/13 首领区正是这种情况：门就在出生点正前方
    #      5~10 米，而眼睛法在 10 米外检不到门（眼睛只有几像素）⇒ 先扫门必然白转 8 个方向。
    # ★ 2026-11-28 19:4x（作者指出"忽略了工作流里的闭环"）：战斗区改用**目标闭环**。
    #   之前是固定流水线（开怪→直走→找门→接近），任一步不适用就整体空转；
    #   现在以"阶段推进"为唯一目标，每轮观测后**只选一个动作**：
    #   关面板 / 按 F（仅标签为随意门）/ 朝门走 / 站住等提示 / 直走 / 抖动脱困，
    #   停滞则升级（转 30° → 战术退出 → 叫人）。
    if _advance_stage_loop(self, max_seconds=150.0, tag="battle"):
        log.info("战斗区：目标闭环过区成功")
        return
    # 兜底：目标环也用尽 ⇒ 退回 M7A 纯直走路线
    if _exit_route_m7a(self, rounds=2, walk_seconds=10.0):
        log.info("战斗区：兜底 M7A 路线过区成功")
        return

    _wf_k0 = _stage_key()
    if _walk_until_f_or_stage(self, max_seconds=10.0):
        # ★ 2026-11-28 18:5x 实机**假成功**：这个函数返回 True 只表示"看到了门 / 出现了 F 提示"，
        #   并不是过区（日志写着"已过区"，阶段仍是 4/13）。闭环纪律：必须用**阶段键变化**验证。
        _wf_k1 = _stage_key()
        _really_passed = (_wf_k0 is not None and _wf_k1 != _wf_k0)
        _receipt({"kind": "walk_forward", "stage_before": _wf_k0},
                 "walk 10s + poll F", {"stage_after": _wf_k1},
                 "success" if _really_passed else "blocked")
        if _really_passed:
            log.info("直走 + 见 F 就按 ⇒ 阶段已变化（%r → %r），确认过区", _wf_k0, _wf_k1)
            return
        log.info("直走时看到了门 / 出现 F 提示，但阶段未变（%r）⇒ 不算过区，转入接近门流程",
                 _wf_k1)

    # ①.5 **没有敌人时先找出口**（2026-11-26 02:5x 实机：这轮没敌人 ⇒ 直接进网格巡逻，
    #      而巡逻里的"补走 + 长距扫场"会先撞墙 100 秒。出口判据应该优先。）
    if _find_random_door(self):
        log.info("已进入随意门 ⇒ 交给主循环处理「选择下一站」")
        return

    # ①.6 逐个门候选试（YOLO 候选 + F 标签确认；夜景区靠这条）
    # 2026-11-29 11:4x: 门只有一扇且必在前方, 不再逐个试候选/拉黑, 改为直走+只按白名单F (M7A 做法)
    if WALK_F_BLIND_FALLBACK and _walk_f_gated(20.0):
        log.info("门候选尝试成功 ⇒ 交给主循环处理「选择下一站」")
        return

    # ② 主路径：**统一走 I7 过门链**（作者 2026-11-29 裁定 A）
    #   ★ 原先是"网格巡逻 90 秒"（每段走 6 秒 + 转 90°，内含 _long_sweep）——
    #     已删除：属"放任漫游/扫场"，与「找不到门正面就直接重置」冲突。
    _door_term2 = _exit_door_strict()
    if _door_term2 == "EXIT_PASSED":
        return
    if _door_term2 == "SETTLE_REPORT":
        log.info("战斗区：过门链终态=SETTLE_REPORT（结算报告页）⇒ 停手，交回主循环收尾")
        return

    # ②.5 巡逻也没结果 ⇒ 再环视一次找「随意门」（出口判据比门框可靠）
    if not (self.stage_finish or self.end_loop):
        try:
            if _find_random_door(self):
                if _press_f_series(None):
                    log.info("巡逻无果但环视找到随意门 ⇒ 已进门")
                    return
        except Exception as exc:             # noqa: BLE001
            log.warning("环视找随意门异常：%s: %s", type(exc).__name__, exc)

    # ③ 都没结果 ⇒ **结算本局并开新局**
    #   ★ 2026-11-24 18:17 对照 M7A 日志发现：它在同一类区域每次都**从新局进场**，
    #     按 W 后 0.3 秒就「检测到敌对目标」、战后立刻看到门并「检测到F交互图标」。
    #     而我们一直在**续档**（继续进度），位置异常 ⇒ 巡逻 90 秒既没敌人也没门。
    #     所以这里换成"结算 + 开新局"，比续档重进干净得多。
    if self.stage_finish or self.end_loop:
        return
    log.info("巡逻无果 ⇒ 结算本局并开新局（续档位置异常，M7A 都是从新局进场）")
    try:
        if entry.settle_current_run():
            entry.clear_settlement_pages()
            if entry.navigate_to_mode_select(timeout=300, enter_run=True):
                log.info("新局已开 ⇒ 清空 current_stage 重新处理")
                self.current_stage = ""
                return
    except Exception as exc:                      # noqa: BLE001
        log.warning("结算+开新局失败：%s: %s", type(exc).__name__, exc)
    log.info("退回续档重进")
    if self.process_re_enter():
        log.info("重进成功 ⇒ 清空 current_stage 让主循环重新处理")
        self.current_stage = ""


#: F 提示右侧的**文字标签**区域（比例）。实测 (0.50, 0.55, 0.22, 0.06) 能读出「造物调试台」。
# ★ 2026-11-29 19:1x 实测定案：旧值 (0.50,0.55,0.22,0.06) 只截到 **F 图标本身**，
#   OCR 读出来是一个 'F'（所以 F_PRESS_WHITELIST 永远不通过 ⇒ 永远不按 F）。
#   标签文字（如「随意门」）在 **x 0.60~0.75 / y 0.51~0.59** 这一带。
#   四组候选实测：现用→'F'；C(0.58,0.50,0.20,0.10)→'随意门'；
#   C2(0.60,0.51,0.15,0.08)→'随意门'；E(0.62,0.52,0.18,0.08)→'随意门'。取 C2。
#: F 提示标签的**单行**裁剪区（历史值，保留兼容）。
#: 实测 8 帧（2026-12-01 门 ×6 / 2026-12-13 宝箱 ×2）标签中心固定在 (0.652~0.664, 0.566~0.567)。
PROMPT_LABEL_CROP = (0.55, 0.51, 0.20, 0.08)

#: ★ 2026-12-13（作者要求）：F 提示可能**多条上下堆叠** ⇒ 用竖向带一次读完。
#:   米游社实测说明：交互项按「离你由近到远」从上到下排列。
#:   带子覆盖 4~5 行（单行高约 0.055）。
PROMPT_BAND_CROP = (0.52, 0.45, 0.30, 0.32)


def read_prompt_labels() -> list:
    """读 F 提示竖带里的**所有**标签，返回 ``[(label, ry), ...]``（按 y 从上到下）。

    ★ 2026-12-13（作者）：F 互动只出现在屏幕特定区域，多条时**上下排列**。
      实测标签中心 x≈0.65、单行 y≈0.567；带子取 y 0.45~0.77 覆盖 4~5 行。
      由近到远从上到下（米游社实测），所以**列表顺序 = 交互优先级顺序**。
    """
    try:
        rows = _ocr_frame_norm()
    except Exception:                        # noqa: BLE001
        return []
    x1, y1, w, h = PROMPT_BAND_CROP
    out = []
    for txt, rx, ry in rows:
        if not txt or not txt.strip():
            continue
        if not (x1 <= rx <= x1 + w and y1 <= ry <= y1 + h):
            continue
        out.append((txt.strip(), ry))
    out.sort(key=lambda t: t[1])
    return out


def _prompt_label_ours() -> str:
    """**我们自己的帧**读 F 提示文字（作者 2026-11-30 修 3）。

    auto 通道在部分界面里拿到的是"没有 UI 的背景层"（暂停面板已实测），
    F 提示文字同样可能读不到 ⇒ 优先用我们帧的 OCR。
    """
    # ★ 2026-12-13（作者）：多条 F 提示**上下堆叠** ⇒ 用竖带读全部，再按白名单优先级挑。
    #   优先级：随意门（过区）> 战利品类（宝箱）> 事件 > 其余白名单；同级按 y 从上到下（近→远）。
    labels = read_prompt_labels()
    if not labels:
        return ""
    _prio = ("随意门", "贵重战利品", "战利品", "混沌药箱", "事件", "结束", "退出")
    for want in _prio:
        for txt, _ry in labels:
            if want in txt:
                if len(labels) > 1:
                    log.info("F 提示共 %d 条：%r ⇒ 选 %r", len(labels),
                             [t for t, _ in labels], want)
                return txt
    # 都不在优先级表里 ⇒ 取最上面那条（最近）
    return labels[0][0]


def _prompt_fallback_count() -> int:
    """竖带读不到而退回单行兜底的累计次数（落盘，跨进程）。"""
    import json
    try:
        p = _runtime_state_path()
        if not p.is_file():
            return 0
        d = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
        return int(d.get("prompt_fallback_count", 0) or 0)
    except Exception:                        # noqa: BLE001
        return 0


def _record_prompt_fallback() -> None:
    """兜底触发一次就 +1（写盘失败不影响流程）。"""
    import json
    try:
        p = _runtime_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        old = {}
        if p.is_file():
            try:
                old = json.loads(p.read_text(encoding="utf-8", errors="replace") or "{}")
            except Exception:                # noqa: BLE001
                old = {}
        old["prompt_fallback_count"] = int(old.get("prompt_fallback_count", 0) or 0) + 1
        p.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:                        # noqa: BLE001
        pass


def _prompt_label() -> str:
    """读 F 提示旁边的文字标签：区分「造物调试台」（台座）与「事件」（金框事件）等。"""
    from sr_od.app.div_uni.m7a_compat import auto

    # ★ 修 3（2026-11-30）：先读**我们自己的帧**（auto 通道在部分界面拿到的是无 UI 背景层）
    try:
        lab = _prompt_label_ours()
        if lab:
            return lab
    except Exception:                        # noqa: BLE001
        pass
    # ★ 2026-12-13（作者裁决）：保留兜底但**打日志 + 计数**。
    #   竖带（read_prompt_labels）正常时不该走到这里；若长期 0 次触发，就说明兜底可以删。
    #   计数落盘（键 prompt_fallback_count），累积到 --min 次后可考虑移除。
    try:
        _lab_old = (auto.get_single_line_text(crop=PROMPT_LABEL_CROP, max_retries=1) or "").strip()
        if _lab_old:
            # ★ 2026-12-14：**只有真救回标签才计数**。
            #   旧写法在「屏幕上根本没有 F 提示」时也记一次（实测刷到 43 次假账），
            #   于是无法用它判断“竖带是否覆盖不足”。
            _record_prompt_fallback()
            log.info("F 标签：竖带没读到 ⇒ **单行兜底救回**（累计 %d 次）｜%r",
                     _prompt_fallback_count(), _lab_old)
        return _lab_old
    except Exception:                        # noqa: BLE001
        return ""


def _is_craft_device(label: str) -> bool:
    """标签是不是「造物调试台」（加权奇物台座）。

    ★ 2026-11-26 01:2x 作者指出：图片里那个**金框「F 事件」还没被互动**。
      实测按 F 触发的是旁边的造物调试台（弹出"选择加权奇物"面板），
      关掉面板对推进毫无帮助 ⇒ 见到"调试台"标签就不按，优先去找「事件」。
    """
    lab = label or ""
    return ("调试台" in lab) or ("加权奇物" in lab)


#: 交互目标签名容差与"已处理"冷却（同一台造物调试台会一直显示 F，处理过就别再按）
EV_SIG_TOL = (120, 100, 100)
EV_COOLDOWN = 900.0


def _interact_candidates(self, use_templates: bool = True, bgr=None) -> list:
    """**可交互候选 = event ∪ door**（YOLO 两类都取），定性交给 F 标签。

    ★ 2026-11-28 09:4x 实测（session 20261128-082808-r27unify 的帧 3/6/10/13/14）：
      DLC 模型把区域里那种「粉色画框（带眼睛）」一律判成 **door**，`event` 类**恒为空**：

          帧3  door=[(855,324)-(957,466)]   event=[]
          帧13 door=[(708,-9)-(1326,819)]   event=[]

      而 ``DivergentUniverse.detect_events()`` 写死 ``target_class="event"``
      ⇒ 在只有这类目标的区域，"事件检测"永远为空（日志里的「没看到事件框」其实是
      **候选被 class 过滤掉了**，不是区域里没事件）。
      所以这里同时取两类，**由 F 标签定性**：`随意门` = 出口，其它（事件/台座…）= 事件。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    out: list = []
    for cls in ("event", "door"):
        try:
            got = auto.find_element(
                target={"model_path": "./assets/model/divergent.onnx",
                        "names": ["door", "event"], "target_class": cls},
                find_type="yolo_with_multiple_targets", threshold=0.2)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_interact_candidates 跳过异常项', exc)
            continue
        for b in (got or []):
            out.append(b)
    # ★★ 2026-11-30（作者拍了两张事件素材）：YOLO 是概率性的（同一帧有时 0 个框），
    #   模板匹配是确定性的。**在同一次调用内**合并，不另开第二个检测函数（单一入口）。
    if use_templates:
        try:
            from sr_od.app.div_uni.m7a_port import event_templates as _ET

            _fr = bgr if bgr is not None else _frame_grab()
            for b in _ET.find_event_boxes(_fr) or []:
                out.append(b)
        except Exception as exc:                    # noqa: BLE001
            log.debug("事件模板匹配跳过 %s: %s", type(exc).__name__, exc)
    # 去重：IoU > 0.7 视为同一个
    uniq: list = []
    for b in out:
        (ax1, ay1), (ax2, ay2) = b
        dup = False
        for c in uniq:
            (bx1, by1), (bx2, by2) = c
            ix = max(0, min(ax2, bx2) - max(ax1, bx1))
            iy = max(0, min(ay2, by2) - max(ay1, by1))
            inter = ix * iy
            union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
            if union > 0 and inter / union > 0.7:
                dup = True
                break
        if not dup:
            uniq.append(b)
    return uniq


def _ev_sig(box):
    (x1, y1), (x2, y2) = box
    return (int((x1 + x2) // 2), int(x2 - x1), int(y2 - y1))


#: 已处理过的交互目标（**模块级**：造物调试台是世界对象，跟哪个循环对象无关；
#: 扫场/走门路径也会经过它，必须共用同一份登记表，否则会反复触发）
_EV_DONE: list = []

#: 事件流程进行中（作者裁定 A）：期间**禁止横移 A/D、禁止 after_battle_find_door 的扫门转向**
_EVENT_FLOW: dict = {"on": False}


def _ev_handled(box) -> bool:
    sig = _ev_sig(box)
    now = time.monotonic()
    for old, ts in _EV_DONE:
        if (now - ts) <= EV_COOLDOWN and all(
                abs(a - b) <= tol for a, b, tol in zip(sig, old, EV_SIG_TOL)):
            return True
    return False


def _mark_ev(box) -> None:
    _EV_DONE.append((_ev_sig(box), time.monotonic()))


def _clear_ev_marks(why: str = "") -> None:
    """清空"事件已处理"标记（**重置位置之后必须清**）。

    ★ 2026-11-30 实测（r113）：事件被判 BEHIND 时被 `_mark_ev` 标成"处理过"，
      重置回到正面后同一事件仍被跳过（日志「共枚举 1 个候选，成功互动 0 个」），
      ⇒ 事件永远不互动。重置 = 位置变了，旧标记不该继续生效。
    """
    n = len(_EV_DONE)
    _EV_DONE.clear()
    if n:
        log.info("事件标记已清空（%d 条）%s", n, f"：{why}" if why else "")


def _any_handled_in_view(owner) -> bool:
    """视野里的事件框是否**全部**已处理过（用来自动跳过"一直亮 F"的造物调试台）。"""
    try:
        evs = owner.detect_events() or []
    except Exception:                        # noqa: BLE001
        return False
    return bool(evs) and all(_ev_handled(b) for b in evs)


def _event_close_pos():
    """事件右侧面板的关闭按钮**框** ``((x1,y1),(x2,y2))``（找不到返回 None）。

    ★ 2026-11-25 19:1x 踩了两次：
      ① ``auto.find_element`` 返回的是**框**，我却用 ``@(%d,%d)`` 当日志点 ⇒ 刷一屏 logging error；
      ② 改成"返回中心点"后，``click_element_with_pos`` 内部按 ``(left,top),(right,bottom)`` 解包
         ⇒ TypeError: cannot unpack non-iterable int object。
      **结论：这个函数返回框，日志用 %r 打印，点击直接传框。**
    """
    from sr_od.app.div_uni.m7a_compat import auto

    return auto.find_element(EVENT_CLOSE_TEMPLATE, "image", 0.85, crop=EVENT_CLOSE_CROP)


def _dismiss_event_panel(max_seconds: float = 8.0, max_clicks: int = 3) -> bool:
    """关掉「造物调试台 · 选择拟造物品」这类**右侧面板**（右上角 ✕）。

    ★ 2026-11-25 18:44 实机：``_approach_target`` 成功按 F 后弹出这个面板，
      而 ``_dismiss_panels`` 不认识它 ⇒ 阶段行消失、界面 unknown、干等 6 分钟（12 分钟白跑）。
      模板 ``event_close.png`` 从该帧抠出：面板帧 1.000 / 普通帧 ≤0.363。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    deadline = time.monotonic() + max_seconds
    clicked = 0
    while time.monotonic() < deadline:
        pos = _event_close_pos()
        if pos is None:
            if clicked:
                log.info("事件面板已关闭（关闭按钮消失，共点 %d 次）", clicked)
            return True
        clicked += 1
        if clicked > max_clicks:
            log.warning("事件面板点了 %d 次仍没关掉", max_clicks)
            return False
        log.info("看到事件面板的关闭按钮 @%r ⇒ 点击（第 %d 次）", pos, clicked)
        auto.click_element_with_pos(pos)
        time.sleep(1.2)
    return _event_close_pos() is None


#: 面板底部提示文字（点空白/任意处关闭）—— 闭环的"验"只看这几种，不改判据本身
PANEL_PROMPT_TEXTS = ("点击空白处关闭", "点击任意处关闭", "点击继续", "点击空白关闭")


#: 「点击空白处关闭」这类提示固定在画面底部横幅（比例，1080/4K 通用）
PANEL_PROMPT_CROP = (0.28, 0.86, 0.45, 0.10)



#: 底部横幅「点击空白处关闭」区域（比例）。实测标定（2026-11-29 11:1x）：
#:   有提示帧 1100x619 亮像素 282/30690 = 0.92%；无提示帧 0/93312 = 0.00%
PANEL_BAND = (0.28, 0.86, 0.45, 0.10)
#: 亮像素占比阈值（>0.3% 判为"提示还在"）
PANEL_BAND_MIN_RATIO = 0.003
#: 关面板时点的"安全空白点"（底部左侧，远离卡牌/按钮）
PANEL_SAFE_POINT = (0.10, 0.93)


def _band_bright_ratio(frame=None) -> float:
    """底部横幅区域的**亮像素占比**（判定"提示还在"用，纯 numpy，~2ms）。"""
    import cv2
    import numpy as np

    if frame is None:
        frame = _frame_grab()
    if frame is None:
        return 0.0
    h, w = frame.shape[:2]
    x1, y1, cw, ch = PANEL_BAND
    roi = frame[int(y1 * h):int((y1 + ch) * h), int(x1 * w):int((x1 + cw) * w)]
    if roi.size == 0:
        return 0.0
    v = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 2]
    return float((v > 200).sum()) / float(v.size)


def _dismiss_panels_fast(max_rounds: int = 8, wait: float = 0.25) -> bool:
    """快速连点关掉「点击空白处关闭」类面板（支持**连续多个**）。

    ★ 2026-11-29 11:1x 提速（实测 OCR 全屏 1615ms，关一个面板要两次 ⇒ 5~7 秒）：
      判定改成底部横幅**亮像素占比**（≈2ms），每轮：有提示才点，点完等动画再看。
      约束：**没提示绝不点**（避免空白点击误触场景交互）；点固定安全点 (0.10, 0.93)。
    """
    for i in range(max_rounds):
        r = _band_bright_ratio()
        if r <= PANEL_BAND_MIN_RATIO:
            return True                     # 没提示了
        fw = 1920
        fh = 1080
        try:
            fr = _frame_grab()
            if fr is not None:
                fh, fw = fr.shape[:2]
        except Exception as exc:                    # noqa: BLE001
            log.debug('_dismiss_panels_fast 忽略异常', exc)
        # ★ 2026-12-15 实测：`_frame_grab()` 是**原生 4K**（frame_contract 保证），
        #   再乘 `_native_scale()` 就 double 了 ⇒ py=2160*0.93*2=4017 > 2160（点出屏幕外）！
        #   日志「点空白 @(768, 4017)」就是这么来的。这里直接用帧尺寸（原生像素）。

        px = int(fw * PANEL_SAFE_POINT[0])
        py = int(fh * PANEL_SAFE_POINT[1])
        log.info("关面板 第 %d 轮（横幅亮占比 %.3f）⇒ 点空白 @(%d, %d)", i + 1, r, px, py)
        _decide("panel_close_fast", round=i + 1, ratio=round(r, 3))
        _sendinput_click(px, py)
        time.sleep(wait)
    log.warning("关面板 %d 轮仍未关掉 ⇒ 放弃（交给高层报告）", max_rounds)
    return _band_bright_ratio() <= PANEL_BAND_MIN_RATIO


def _panel_prompt_present() -> bool:
    """面板提示文字是否**还在**（纯 OCR，不发任何输入 —— 验证步骤必须只读）。

    ★ 2026-11-29 11:2x 提速：实测 `perform_ocr()` 全屏 OCR = **1615 ms**，
      而关面板一轮要调它 2~3 次 ⇒ 每次关面板 5~7 秒。
      提示文字位置固定（底部横幅）⇒ 先只 OCR 那条窄带（≈200ms），
      窄带没命中再回退全屏（保持召回率）。
    """
    # ① 最快：底部横幅亮像素（≈2ms）—— 标定：有提示 0.92% / 无提示 0.00%
    try:
        if _band_bright_ratio() <= PANEL_BAND_MIN_RATIO:
            return False                     # 明显没有提示，直接判"不在"
    except Exception as exc:                        # noqa: BLE001
        log.debug('_panel_prompt_present 忽略异常', exc)
    # ② 窄带 OCR（≈200ms）
    try:
        txt = _ocr_line(PANEL_PROMPT_CROP) or ""
        if any(t in txt for t in PANEL_PROMPT_TEXTS):
            return True
    except Exception as exc:                        # noqa: BLE001
        log.debug('_panel_prompt_present 忽略异常', exc)
    # ★ 实测：`_find_text_pos` 每条文本走一次全屏 OCR（1.6s × 4 = 6.4s！）。
    #   改成**一次** perform_ocr 扫全部结果，最多 1.6s。
    try:
        from sr_od.app.div_uni.m7a_compat import auto

        auto.take_screenshot()
        auto.perform_ocr()
        for _b, (txt, _sc) in (auto.ocr_result or []):
            t = txt or ""
            if any(p in t for p in PANEL_PROMPT_TEXTS):
                return True
    except Exception as exc:                        # noqa: BLE001
        log.debug('_panel_prompt_present 忽略异常', exc)
    return False


def _dismiss_panel_verified(self, name: str = "panel", tries: int = 2) -> bool:
    """**点空白关面板的闭环版**：做（M7A 原码 `check_click_close`）→ 验 → 不行再来。

    ★ 2026-11-28 16:0x 作者要求「操作要闭环」。这里不改 M7A 的 `check_click_close`
      （它内部自己点空白），而是在**外面**加验证：

        做：check_click_close()      —— 原码，返回 True 表示"点过了"
        验：2 秒内「点击空白处关闭」文字消失 **或** 阶段行恢复
        否则：最多重试 `tries` 次，并写 decision[panel_close] 记录每次的验证结果

    这样"点了但没关掉"的情况会重试，而不是默默进入下一轮（以前就是这样漏掉的）。
    """
    handled = False
    for i in range(max(1, tries)):
        clicked = False
        try:
            clicked = bool(self.check_click_close())
        except Exception as exc:             # noqa: BLE001
            log.warning("[闭环] %s check_click_close 异常：%s: %s", name, type(exc).__name__, exc)
        if not clicked:
            # 没有面板可点 ⇒ **return False**（本轮没处理过面板）。
            #   ★ 不能用 `handled or ...`：那样"本来就没面板"会返回 True，
            #   主循环会以为处理过面板、把 panel_name 置位并跳过后续处理。
            return handled and not _panel_prompt_present()
        handled = True
        ok = False
        # 2026-11-29 11:2x: 原来固定 5x0.4s=2s 且每次全屏 OCR；改成 6x0.15s 快轮询，命中即返回
        for _ in range(6):
            time.sleep(0.15)
            if not _panel_prompt_present():
                ok = True
                break
            if _stage_text():
                ok = True
                break
        _decide("panel_close", which=name, try_index=i, verified=ok)
        log.info("[闭环] 关面板(%s) 第 %d 次：%s", name, i + 1, "已关闭" if ok else "仍可见，重试")
        if ok:
            return True
    return handled and not _panel_prompt_present()


def _dismiss_panels(self, max_seconds: float = 25.0) -> bool:
    """反复处理模态面板（选祝福/愿力满盈/选站点卡/点击空白处关闭…），直到没人接手。

    ★ 2026-11-24 22:56 实机取证（debug/rec4k/r_0028.png）：战斗赢完游戏弹出
      「你战胜了普通敌人，可选择1次祝福」的模态界面，而我们的巡逻循环正按 W/点鼠标，
      90 秒都没回主循环 ⇒ `check_title()` 没机会处理它，阶段当然不推进。
      所以巡逻/走门这类长循环必须**自己**顺手处理面板。
    返回 True 表示这段时间内确实处理过至少一个面板。
    """
    handled = False
    deadline = time.monotonic() + max_seconds
    idle = 0
    while time.monotonic() < deadline:
        hit = False
        # ★ 点空白关面板改闭环（验证提示消失/阶段行恢复），其余两个 check_* 保持原样
        try:
            if _dismiss_panel_verified(self, "dismiss_panels"):
                hit = True
                handled = True
        except Exception as exc:             # noqa: BLE001
            log.warning("[闭环] dismiss_panels 关面板异常：%s: %s", type(exc).__name__, exc)
        for fn in ((self.check_title, self.check_auto_battle) if hit else
                   (self.check_title, self.check_auto_battle)):
            try:
                if fn():
                    hit = True
                    handled = True
                    break
            except Exception as exc:                 # noqa: BLE001
                log.debug('_dismiss_panels 忽略异常', exc)
        if hit:
            idle = 0
            time.sleep(0.8)
        else:
            idle += 1
            if idle >= 2:
                break
            time.sleep(0.5)
    if handled:
        log.info("巡逻/收尾期间顺便处理了模态面板")
    return handled


def _retreat_to_entrance(self, attempts: int = 3, walk_seconds: float = 8.0) -> bool:
    """**固定脱困**：转身朝入口方向前进，沿途轮询 F / 阶段变化。

    ★ 2026-11-25 20:0x：多轮实机里角色最后都停在「ZZZ 装饰门」前，而
      "画面差"这个度量在贴墙/贴门时不可靠（差异本来就只有 1.0~1.5）。
      所以这里**不依赖任何位移度量**，改用固定动作序列：
        转身 180° → 连续前进 N 秒（期间查 F/阶段）→ 稍偏一点再来一次。
      差分宇宙的区域出口通常就在入口方向（进区时是背对入口往里走）。
    """
    for i in range(attempts):
        # ★ 2026-11-29 21:0x（作者裁定 A）：**不再掉头**。
        #   「脱困只适用于中间有障碍物挡住一下这种情况；掉头这种，还不如直接重置」
        log.info("脱困 %d/%d：被挡 ⇒ 直接重置位置（不再掉头 180°）", i + 1, attempts)
        try:
            _reset_position_closed(timeout=90.0)
        except Exception as exc:             # noqa: BLE001
            log.warning("脱困：重置位置异常 %s: %s", type(exc).__name__, exc)
        if _stage_key() is not None:
            log.info("脱困：重置后已回到局内")
            return True
        return False
        # ★ 2026-12-14：这里原来还有两句「偏 35° 再试」（`_turn_step` + sleep），
        #   但它们在 `return False` 之后 ⇒ **永远不执行**（vulture/ruff 都报死代码）。
        #   而它想做的事与作者 2026-11-29 的裁决**相反**：
        #   「脱困只适用于中间有障碍物挡住一下这种情况；掉头这种，还不如直接重置」
        #   ⇒ 重置后仍在局外就交上层处理，**不要**再转身乱试。
        #   所以正确处理是删掉这两句，而不是把它们"修活"。
    log.warning("脱困 %d 次都未成功", attempts)
    return False


#: 「模拟宇宙 · 事件」页（2026-11-26 02:0x 取证）：左上角写着「差分宇宙 / 事件」
#: 实测 (0.00,0.05,0.25,0.10) 能读出「事件」（站点选择页读作「选择下一站」，正好区分）
EVENT_PAGE_TITLE_CROP = (0.00, 0.05, 0.25, 0.10)
#: 事件页右下角的「▼ 继续」按钮
EVENT_PAGE_NEXT = (1585, 719)
#: 事件选项页的「确定」按钮
#: ★ 2026-11-28 07:5x 实测标定（1920×1080 空间）：按钮中心 **(1703, 806)**。
#:   旧的 (1703, 689) **y 高了 117px**，点在上方的选项文字上 ⇒ 反复"重新选中同一项"，
#:   正文不变、连点 7 次无反应（那轮卡住的直接原因）。
EVENT_PAGE_CONFIRM = (1703, 806)
#: 选项页右侧文本区（用来判断"是否出现了选项/确定"）
EVENT_CHOICE_CROP = (0.72, 0.52, 0.26, 0.16)


def _is_event_page() -> bool:
    """当前是不是「模拟宇宙 · 事件」分页界面（阶段行会消失，但不是站点选择）。"""
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        title = auto.get_single_line_text(crop=EVENT_PAGE_TITLE_CROP, max_retries=1) or ""
    except Exception:                        # noqa: BLE001
        return False
    # 注意：站点选择页左上角也写「差分宇宙」⇒ 必须要求出现「事件」，且排除「选择下一站」
    return ("事件" in title) and ("选择" not in title)


def _event_choice_visible() -> bool:
    """事件页里是否已出现「确定」按钮（= 到了选项/结局确认页）。"""
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        txt = auto.get_single_line_text(crop=EVENT_CHOICE_CROP, max_retries=1) or ""
    except Exception:                        # noqa: BLE001
        return False
    return "确定" in txt


def _find_text_pos(target: str, min_y: float = 0.45):
    """OCR 找按钮文字的中心点（只在下半屏找，避开正文里的同名文字）。

    ★ 2026-11-28 07:4x：事件选项页的「确定」位置会随选项文本换行而变，
      写死坐标必然踩空（旧常量 1703,689 就在按钮右侧空白）。改为按文字点，
      找不到才退回常量坐标。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        auto.perform_ocr()
    except Exception:                        # noqa: BLE001
        return None
    best = None
    for box, (text, score) in (auto.ocr_result or []):
        if target not in (text or ""):
            continue
        try:
            tl, br = auto.calculate_text_position(box, False)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_find_text_pos 跳过异常项', exc)
            continue
        cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
        if cy < min_y * 1080:
            continue
        if best is None or float(score) > best[0]:
            best = (float(score), cx, cy)
    return (best[1], best[2]) if best else None


def _choice_page_title() -> str:
    """识别「选择页」标题（请选择奇物/祝福/方程/奇迹），返回标题文字或空串。"""
    from sr_od.app.div_uni.m7a_compat import auto

    from sr_od.app.div_uni.m7a_port import choice as CH

    # ★ 2026-12-01 实机修：**战后"选择祝福"页标题在左上角**（实测 rx=0.079 ry=0.073，
    #   和「差分宇宙」logo 同一行），居中那两个 crop 完全读不到 ⇒ `_choice_page_title()`
    #   返回空串 ⇒ `_handle_choice_page()` 第一行就 return False（选卡一步都没做）。
    #   现在把左上角也纳入候选区域（先试左上，再试居中）。
    # ★ 2026-12-11 实机：原先首个裁剪区起点 y=0.05，把标题「选择祝福」(y=0.073) 上半切掉
    #   ⇒ `_choice_page_title()` 返回空 ⇒ `_handle_choice_page()` 第一行直接 return False。
    #   放宽到上边界 0.02 / 高 0.12（标题在 0.045~0.075 之间，留足余量）。
    for crop in ((0.01, 0.02, 0.20, 0.12),
                 (0.28, 0.05, 0.44, 0.09),
                 (0.28, 0.45, 0.44, 0.09)):
        try:
            txt = auto.get_single_line_text(crop=crop, max_retries=1) or ""
        except Exception:                    # noqa: BLE001
            txt = ""
        for k in CH.CHOICE_TITLES:
            if k in txt:
                return k
    # ★ 2026-12-11 实机：裁剪区里读不到标题（只给「差分宇宙」），但整帧 OCR 能看到
    #   「选择祝福」(x=0.079 y=0.073) ⇒ 加整帧兜底，避免「标题空 ⇒ 一步都不做」。
    try:
        rows = _ocr_frame_norm()
        for (t, x, y) in rows:
            if (y or 0.0) >= 0.25:
                continue
            for k in CH.CHOICE_TITLES:
                if k in (t or ""):
                    log.info("选择页标题（整帧兜底）= %r（x=%.3f y=%.3f）", k, x or 0.0, y or 0.0)
                    return k
    except Exception as exc:                    # noqa: BLE001
        log.debug("选择页标题整帧兜底失败：%s", exc)
    return ""


def _find_confirm_point_ref(bgr=None):
    """**用 OCR 找「确认」按钮**在参考空间(4K)里的坐标（作者 2026-12-01 裁定 B）。

    为什么不再写死坐标：
        不同选择页（奇物/祝福/方程/奇迹）的确认按钮位置不一样 ——
        实测「选择你的奇迹」的「确认」在 (0.599, 0.899)，
        而 `choice.CONFIRM_XY=(0.885,0.898)` 是给「选择奇物/祝福」标定的 ⇒ 点空。

    :return: (x, y) 参考坐标；找不到返回 None
    """
    try:
        rows = _ocr_frame_norm(bgr)
    except Exception:                                  # noqa: BLE001
        return None
    # 2026-12-02 实测：事件页按钮写「确定」（ry≈0.642），选择页写「确认」（ry≈0.90）
    cands = [(rx, ry) for (t, rx, ry) in rows
             if any(k in (t or "") for k in ("确认", "确定")) and ry >= 0.45]
    if not cands:
        return None
    rx, ry = min(cands, key=lambda p: abs(p[1] - 0.90))     # 取最靠底部那条
    return int(rx * REF_W), int(ry * REF_H)


def _station_wants_redraw(names) -> bool:
    """**要不要重抽**（作者 2026-12-16 定）。

    「如果没有**战斗类以及更高优先级**的站点卡，那就重抽；重抽次数用尽了就按我们的优先级选」。

    · 战斗类 = 战斗 / 精英；更高优先级 = 空白 / 商店  ⇒ 可接受集合 = STATION_PRIORITY[:4]
    · 固定区（首领 / 休整）出现就只能选 ⇒ 不重抽
    · 候选读不到 ⇒ 不重抽（让上层按失败处理）
    """
    names = [n for n in (names or []) if (n or "").strip()]
    if not names:
        return False
    from sr_od.app.div_uni.m7a_port import station_policy as _SP

    if any(_SP.is_fixed(n) for n in names):
        return False
    # ★ 2026-12-18（新增「转化」后）：原来写死 `[:4]`（空白/商店/战斗/精英）—— 插进「转化」后 精英 被挤出
    #   ⇒ 精英卡会被误判「要重抽」。改成「空白…精英」这一段（更高优先级 + 战斗类三兄弟：转化/战斗/精英）。
    try:
        _ok = set(_SP.STATION_PRIORITY[: _SP.STATION_PRIORITY.index("精英") + 1])
    except ValueError:
        _ok = set(_SP.STATION_PRIORITY[:4])
    return not any(n in _ok for n in names)


#: 人才管理·招聘阶段：区域卡卡名所在带（实测帧 3303_100919：战斗(0.242,0.514) 财富(0.499,0.515) 铸造(0.756,0.514)）
_TALENT_NAME_BAND = (0.47, 0.55)


def _talent_cards_from_rows(rows) -> list:
    """从 OCR 行里读「招聘阶段」三张区域卡的名字：``[(name, rx, ry), ...]``（按 x 左→右）。

    版式与站点卡不同：卡名在卡面中部（实测 y≈0.514，站点卡 0.70）；描述正文在 0.55~0.61。
    所以只认 y∈`_TALENT_NAME_BAND`、且文字**等于**区域名。
    """
    from sr_od.app.div_uni.m7a_port import station_policy as _SP
    from sr_od.app.div_uni.m7a_port.ocr_text import normalize as _nrm

    out = []
    for (txt, rx, ry) in (rows or []):
        t = _nrm(txt or "").strip()
        if not t:
            continue
        if not (_TALENT_NAME_BAND[0] <= (ry or 0.0) <= _TALENT_NAME_BAND[1]):
            continue
        if not (0.15 <= (rx or 0.0) <= 0.85):
            continue
        for nm in _SP.ALL_STATIONS:
            if nm and nm == t:
                out.append((nm, rx, ry))
                break
    out.sort(key=lambda r: r[1])
    ded = []
    for nm, rx, ry in out:
        if ded and abs(ded[-1][1] - rx) < 0.08:
            continue
        ded.append((nm, rx, ry))
    return ded


def _handle_talent_recruit() -> tuple[bool, str]:
    """**人才管理阶段 · 招聘阶段**：读三张区域卡 → 按站点优先级挑 → 点卡 → 点「确认」。

    ★ 2026-12-31（作者同意）：雪鸮面具等「人才管理」效果，过门选完下一站点「确定」后的中间页
      （横幅「招聘阶段，请选择一个区域」）。选中的区域**加入卡组**（以后抽站点时可能抽到它）；
      确认后进下一站（中间可能弹 获得/失去站点卡 → 由 popup_close 处理）。
      挑卡沿用站点卡唯一优先级表 `station_policy`（rank 小=优先）。
    """
    from sr_od.app.div_uni.m7a_port import station_policy as _SP

    frame = _frame_grab()
    if frame is None:
        return False, "抓帧失败"
    try:
        rows = _ocr_frame_norm(frame)
    except Exception:                                  # noqa: BLE001
        rows = []
    cards = _talent_cards_from_rows(rows)
    if not cards:
        return False, "没识别到招聘卡的区域名（OCR 没抓到 战斗/财富/铸造…）"
    names = [c[0] for c in cards]
    best = _SP.best_of(names) or names[0]
    b_rx, b_ry = next((rx, ry) for (n, rx, ry) in cards if n == best)
    log.info("人才管理·招聘：候选=%s ⇒ 选 %s（rank=%d）", names, best, _SP.rank(best))
    _decide("talent", phase="choose", card=best, candidates=names)
    # ① 点卡（卡面中部；选中后卡带金色描边、「确认」变亮）
    _send_click_norm(b_rx, 0.50)
    time.sleep(0.6)
    # ② 找「确认」（底部中间）→ 点
    ok_click = False
    _t0 = time.monotonic()
    while time.monotonic() - _t0 < 3.0:
        try:
            rows2 = _ocr_frame_norm(_frame_grab())
            conf = [(rx, ry) for (t, rx, ry) in rows2
                    if ("确认" in (t or "")) and (ry or 0.0) >= 0.80]
            if conf:
                cx, cy = min(conf, key=lambda p: abs(p[1] - 0.89))
                _send_click_norm(cx, cy)
                ok_click = True
                break
        except Exception:                              # noqa: BLE001
            break
        time.sleep(0.4)
    if not ok_click:
        # ★ 2026-12-31（实机 10:51:52 帧 3424）：选中卡后「确认」变亮绿/深色字，OCR 读不到它（~4s，3425 才又读到）
        #   ⇒ 兜底：还在 talent_recruit 页就点「确认」固定位置（底中 0.50, 0.897；3423/3425 OCR 读数 0.495/0.511, 0.897）
        _k_now = _screen_kind()
        if _k_now != "talent_recruit":
            return False, f"选了 {best}，没找到「确认」按钮，界面已变={_k_now}"
        log.info("人才管理·招聘：OCR 没读到「确认」（选中卡后亮绿）⇒ 兜底点固定位置 (0.50, 0.897)")
        _send_click_norm(0.50, 0.897)
        ok_click = True
    # ③ 等界面离开（轮询 ≤4s，每轮作废快照）
    time.sleep(1.0)
    _t1 = time.monotonic()
    _k_after = "talent_recruit"
    while time.monotonic() - _t1 < 4.0:
        _obs_invalidate()
        _k_after = _screen_kind()
        if _k_after != "talent_recruit":
            break
        time.sleep(0.3)
    if _k_after == "talent_recruit":
        return False, f"选了 {best} 并点了确认，但界面仍是 talent_recruit"
    return True, f"候选={names} ⇒ 选 {best}（rank={_SP.rank(best)}）→ 确认 ⇒ 现在界面={_k_after}"


def _handle_station_select() -> tuple[bool, str]:
    """**选择下一站（站点卡）**：按唯一优先级表挑卡 → 点「确定」→ 验界面消失。

    优先级（作者 2026-12-01 定稿，`station_policy.STATION_PRIORITY`）：
        空白 > 商店 > 战斗 > 精英 > 奇遇 > 铸造 > 财富 > 奖励 > 事件 > 遭遇
    例外：**首领 / 休整是固定区域**，出现就只能选它们。

    实测（2026-12-01 16:0x）：
        · 三张卡的类型文字在 ry≈0.70，rx≈0.40/0.54/0.68
        · 「确定」在 (0.601, 0.894)，「重抽」在 (0.392, 0.894)
        · 点卡 → 卡高亮；点确定 → 界面消失（进入下一区域）

    :return: (成功?, 说明)
    """
    from sr_od.app.div_uni.m7a_port import station_policy as _SP

    frame = _frame_grab()
    if frame is None:
        return False, "抓帧失败"
    try:
        rows = _ocr_frame_norm(frame)
    except Exception:                                  # noqa: BLE001
        rows = []
    # 卡片类型：统一走唯一解析器 `_station_cards_from_rows`（读卡名，带内取字）
    _cards3 = _station_cards_from_rows(rows)
    cards = [(nm, rx) for (nm, rx, _ry) in _cards3]
    if not cards:
        return False, "没识别到站点卡类型（OCR 没抓到 空白/商店/…）"
    names = [n for (n, _rx) in cards]
    best = _SP.best_of(names)
    if best is None:
        return False, f"挑不出最优站点（候选={names}）"
    # ---- 重抽（作者 2026-12-16）：没有战斗类/更高优先级 ⇒ 重抽；次数用尽 ⇒ 按优先级选 ----
    for _rd_i in range(5):
        if not _station_wants_redraw(names):
            break
        # 「重抽N」按钮所在条（M7A 实测几何：crop 560/1920,940/1080,374/1920,56/1080）
        _nob = [t for (t, rx, ry) in rows
                if 0.29 <= rx <= 0.50 and 0.85 <= ry <= 0.95]
        if any("重抽" in (t or "").replace(" ", "")
               and (t or "").replace(" ", "").endswith("0") for t in _nob):
            log.info("选择下一站：候选=%s 都不是战斗类/更高优先级，但**重抽次数已用尽** ⇒ 按优先级选", names)
            break
        log.info("选择下一站：候选=%s 都不是战斗类/更高优先级 ⇒ 重抽（第 %d 次）", names, _rd_i + 1)
        try:
            _decide("station", phase="redraw", candidates=names, attempt=_rd_i + 1)
        except Exception:                           # noqa: BLE001
            pass
        _send_click_norm(0.389, 0.896)              # 「重抽」= 上面那块的中心
        time.sleep(0.6)
        try:
            _rows_rd = _ocr_frame_norm(_frame_grab())
        except Exception:                           # noqa: BLE001
            _rows_rd = []
        if any("无法重抽" in (t or "") for (t, _rx, _ry) in _rows_rd):
            log.info("选择下一站：弹「当前无法重抽」⇒ 次数用尽，按优先级选")
            break
        try:
            from sr_od.app.div_uni.m7a_compat import auto as _auto_rd
            _auto_rd.click_element("./assets/images/zh_CN/base/confirm.png", "image", 0.9)
        except Exception as exc:                    # noqa: BLE001
            log.debug("重抽确认按钮：%s", exc)
        time.sleep(1.6)
        try:
            rows = _ocr_frame_norm(_frame_grab())
            _cards3 = _station_cards_from_rows(rows)
            cards = [(nm, rx) for (nm, rx, _ry) in _cards3]
            names = [n for (n, _rx) in cards]
        except Exception:                           # noqa: BLE001
            break
        if not names:
            # ★ 2026-12-16：重抽后读不到卡 ⇒ 不能继续用旧 cards/best（下面 next() 会 StopIteration）
            return False, "重抽后没识别到站点卡类型（OCR 没抓到 空白/商店/…）"
        best = _SP.best_of(names)
        if best is None:
            return False, f"重抽后挑不出最优站点（候选={names}）"
    b_rx = next(rx for (n, rx) in cards if n == best)
    log.info("选择下一站：候选=%s ⇒ 选 %s（rank=%d）", names, best, _SP.rank(best))
    # ① 点卡（卡面中心 y≈0.55）
    _send_click_norm(b_rx, 0.55)
    time.sleep(0.6)
    # ② 找「确定」并点
    # ★ 2026-12-21 run47（15:39:38 首交点卡后）：「确定」没找到 → 等 15 s 重来才成。离线 OCR 帧 0402/0403/0404：
    #   点卡后画面切成「区域说明」版，底部按钮 OCR **只读到「定」**（「确」丢了）⇒ 原判据 `"确定" in t` 恒 False。
    #   改：① 接受「定」② 轮询 2s（淡入/OCR 抖动都可能）。
    ok_click = False
    _t_conf = time.monotonic()
    _conf_exc = False
    while time.monotonic() - _t_conf < 2.0:
        try:
            rows2 = _ocr_frame_norm(_frame_grab())
            conf = [(rx, ry) for (t, rx, ry) in rows2
                    if ("确定" in (t or "") or (t or "").strip() == "定") and ry >= 0.80]
            if conf:
                cx2, cy2 = min(conf, key=lambda p: abs(p[1] - 0.89))
                _send_click_norm(cx2, cy2)
                ok_click = True
                break
        except Exception as exc:                           # noqa: BLE001
            log.warning("选择下一站：找「确定」异常 %s", exc)
            _conf_exc = True
            break
        time.sleep(0.4)
    if not ok_click:
        _why_conf = "（OCR 异常）" if _conf_exc else "（等了 2s 没读到 确定/定）"
        return False, f"选了 {best}，但没找到「确定」按钮{_why_conf}"
    # ★ 2026-12-21（run51 21:45:22 / 21:47:32 两次「成功=False，界面仍在」但下一步已进区）：
    #   原来 sleep 1.2 → **单次** `_screen_kind()`；切区实际要 2~5 s ⇒ 读早了 ⇒ 假失败。
    #   改成轮询（上限 4.0s，每 0.3s 先作废快照再读）—— 判据不变（gone = 不是 station_select）。
    time.sleep(1.0)
    _t_gone = time.monotonic()
    while True:
        _obs_invalidate()
        _k_after = _screen_kind()
        if _k_after != "station_select" or time.monotonic() - _t_gone >= 4.0:
            break
        time.sleep(0.3)
    gone = _k_after != "station_select"
    # ★ 2026-12-16（作者）：「动作后验 = 状态机上的**预期下一个节点**」（见方案-动作后验-预期下一节点.md）：
    #   选完站后应到 in_run（进下一区域）/ popup_close / reward_popup；unknown 算过渡（不判失败、照旧放行）。
    #   去了别的状态 ⇒ 不谎报成功（以前只看 `!= station_select`，什么状态都算成功）。
    if gone and _k_after not in ("in_run", "popup_close", "reward_popup", "unknown"):
        log.warning("选择下一站：动作后没到预期节点：预期=in_run/popup_close/reward_popup 实际=%s ⇒ 不谎报成功", _k_after)
        return False, "动作后没到预期节点（实际=%s）" % _k_after
    # ★ 2026-12-14（FMEA M3）：**选卡后置断言** —— 下一区类型必须在清单里。
    #   事故：盲点选卡 → 抽到「冒险」（当时 ALL_STATIONS 里都没有它）→ 进去没人会处理 → 烧 70 分钟。
    #   现在：一旦发现进了清单外的区域，直接 BLOCKED_UNSUPPORTED_AREA（不再硬走）。
    if gone:
        try:
            _k3 = _stage_key()
        except Exception:          # noqa: BLE001
            _k3 = None
        _nm3 = (_k3[3] if _k3 else "") or ""
        if _nm3 and not _is_known_area(_nm3):
            return False, ("进了清单外的区域「%s」⇒ BLOCKED_UNSUPPORTED_AREA"
                           % _nm3)
    if gone:
        try:
            _k_save = _stage_key()
        except Exception:          # noqa: BLE001
            _k_save = None
        try:
            _save_last_selected_area(best, (_k_save[0] if _k_save else None))
        except Exception:          # noqa: BLE001
            pass
    return gone, f"选 {best}（rank={_SP.rank(best)}）⇒ {'已进入下一区域' if gone else '界面仍在'}"


def _close_choice_detail() -> bool:
    """收起选择页的「拥有祝福 / 拥有方程」详情浮层（点「收起」）；返回是否已离开。

    ★ 2026-12-22（run52 实机 ×2）：浮层展开时标题被盖住 ⇒ `_screen_kind`=choice_detail ⇒ unknown 卡 165s。
      收起按钮实测 @(0.95, 0.29)（0036/0250 帧）；先在右上角裁一块读「收起」定位，读不到用实测点。
    """
    _pt = None
    try:
        _rows_cd = _ocr_crop_rows(_frame_grab(), (0.80, 0.20, 0.20, 0.16))
        _pt = next(((x, y) for (t, x, y) in _rows_cd if "收起" in (t or "")), None)
    except Exception as exc:                 # noqa: BLE001
        log.debug("读「收起」失败（用实测点）：%s", exc)
    if _pt is None:
        _pt = (0.95, 0.29)
    _send_click_norm(_pt[0], _pt[1])
    time.sleep(1.0)
    return _screen_kind() != "choice_detail"


def _handle_choice_page() -> bool:
    """处理**选择页**（奇物/祝福/方程/奇迹）：交给 ui_flow 的**唯一实现**。

    ★ 2026-12-11 收口（作者裁决 A）：原先这里有第二套「点卡+点确认+验证」，
      与 `ui_flow._act(("pick_choice",))` 重复；两条路径各自漂移 ——
      当晚实测 legacy 因标题裁剪区把标题切掉而 `return False`（一步都没做），
      而 ui_flow 路径 00:04 已实机通过。现在：
        · 动作（选卡/确认/验证）只在 `ui_flow.pick_choice` 里；
        · 这里只保留 decide 收据 + 结果日志（流程可观测性）。
    """
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow as _UF

    # ★ 2026-12-29（作者「连续和单步应该同步」）：入口链（process_wish/process_blessing → 这里）不走
    #   flow_step_once ⇒ 没有 `_obs_begin()` ⇒ 动作级存证钩子没挂 ⇒ 20:36–20:38 那段点击没有 input 记录
    #   （cur/fg2/gap 也没了）。这里幂等补挂，与 flow 单步一致。
    _ensure_action_evidence_hook()

    # ★★ 2026-12-13（作者裁决 A）：**标题读不到就不许点**。
    #   实测 18:38 事件「猜拳游戏」：事件页被当成选卡页 ⇒ 点画框中间 (964,839)、
    #   再点右下空白 (3398,1940) ⇒ 报告「选中并确认生效」，实际界面一点没变、
    #   而真正该点的「选择」按钮（我新加的多判据定位器）**根本没被走到**。
    #   旧写法的注释理由是「战斗后选择页有新式版式」⇒ 那是猜测，代价是乱点。
    #   正确做法：标题判不出来 ⇒ 返回 False，把控制权交回（ui_flow 用
    #   `CHOICE_ROW_KEY=愿力满盈`/三卡结构判，比猜标题严格）。
    title = _choice_page_title()
    if not title:
        log.info("选择页标题没读到 ⇒ **不点任何东西**，交回调用方（作者 2026-12-13 裁决 A）")
        return False
    log.info("选择页「%s」⇒ 交给 ui_flow.pick_choice", title)

    try:
        frame = _frame_grab()
        idx, info = CH.pick_card(frame)
        log.info("选择页选卡：第 %d 张（rule=%s，标题=%r）", idx + 1, info.get("rule"), title)
        _decide("choice", phase="choose", card=idx + 1, rule=info.get("rule"), title=title)
    except Exception as exc:                    # noqa: BLE001
        log.warning("选择页选卡信息读取失败：%s: %s", type(exc).__name__, exc)

    ok = False
    try:
        ok = bool(_UF._act(("pick_choice",)))
    except Exception as exc:                    # noqa: BLE001
        log.error("选择页动作异常：%s: %s", type(exc).__name__, exc)

    still = _choice_page_title()
    log.info("选择页%s（%s）", "已关闭" if not still else "仍存在", "success" if ok and not still else "blocked")
    _decide("choice", phase="result", outcome=("success" if ok and not still else "blocked"),
            still_open=bool(still))
    return bool(ok and not still)


def _event_options_right() -> list:
    """读右侧选项区，返回 [(中心x_norm, 中心y_norm, 文本)]（**只读**，不发输入）。

    ★ 2026-12-17（实机 10:58 事件「冥界航行」）：选项 = **标题行 + 紧跟的描述行**。
      · 标题：带 `❇`（旧判据），或 短句（≤12 字）且以「。」结尾、**下方 0.02~0.07 内另有行**（描述）
      · 为什么加「紧跟描述」：描述换行残片也以「。」结尾（实测「厚。」2 字、在描述下 0.03）
        ⇒ 旧「≤8 字 + 。」规则把它当选项 ⇒ 随机点到描述文字（10:58:34 第 2 项「厚。」@(0.714,0.510)）
      · 旧布局（带 ❇ 标记）照旧；没有任何候选才回退「获得/失去/放弃」代价词。
    """
    try:
        rows = _ocr_frame_norm()
    except Exception:                                  # noqa: BLE001
        return []
    right = []
    for (txt, rx, ry) in rows:
        t = (txt or "").strip()
        if rx < 0.62 or not t or not (0.24 <= ry <= 0.86):   # 下界 0.28→0.24：实测首选项标题 y=0.2759 被切
            continue
        right.append((rx, ry, t))
    marked = []
    for (rx, ry, t) in right:
        if "❇" in t:
            marked.append((rx, ry, t))
            continue
        if t.endswith("。") and len(t) <= 12:
            if any(0.02 <= ry2 - ry <= 0.07 for (_rx2, ry2, _t2) in right):
                marked.append((rx, ry, t))
    if marked:
        marked.sort(key=lambda r: r[1])
        return marked
    fallback = [(rx, ry, t) for (rx, ry, t) in right
                if any(k in t for k in ("获得", "失去", "放弃"))]
    fallback.sort(key=lambda r: r[1])
    return fallback


def _event_confirm_visible() -> bool:
    """「确定」是否已经露出来（选项被折叠时它是不见的）。"""
    try:
        for (txt, rx, ry) in _ocr_frame_norm():
            # 实测事件页「确定」在 (rx≈0.886, ry≈0.642)；选择页的「确认」在底部。
            if any(k in (txt or "") for k in ("确定", "确认")) and rx >= 0.72 and 0.45 <= ry <= 0.92:
                return True
    except Exception:                                  # noqa: BLE001
        return False
    return False


def _reveal_event_confirm() -> bool:
    """**让「确定」露出来**（M7A `reveal_event_confirm` 的等价物）。

    实测：选项超过 3 个时会折叠，必须先点一下选项区（选中首项）才滚出「确定」。
    这里点「最后一个选项」——随机策略下它本来就是候选之一，顺带完成“选中”。
    """
    if _event_confirm_visible():
        return True
    opts = _event_options_right()
    if not opts:
        return False
    rx, ry, _t = opts[-1]
    _send_click_norm(rx, ry)
    time.sleep(0.6)
    return _event_confirm_visible()


#: 事件选项页的具名终态（作者 2026-12-02 评审：失败不许静默）
BLOCKED_EVENT_OPTION_UNCONFIRMABLE = "BLOCKED_EVENT_OPTION_UNCONFIRMABLE"
BLOCKED_EVENT_DIALOG_TIMEOUT = "BLOCKED_EVENT_DIALOG_TIMEOUT"

#: 事件选项页参数（评审定稿）
EV_OPTION_TRIES = 10          #: 与 M7A 同值：连续 10 次确认失败就报错
EV_DIALOG_SECONDS = 120.0     #: 与 M7A 同值：整页处理硬超时

def _event_option_pick(max_tries: int = EV_OPTION_TRIES) -> tuple:
    """随机选一个选项并**验证它真的被选中**（失败就换下一个，最多 max_tries 次）。

    :return: (ok, detail)。ok=False 时 detail 里带 BLOCKED_EVENT_OPTION_UNCONFIRMABLE
    """
    import random as _rnd

    started = time.monotonic()
    for attempt in range(1, max_tries + 1):
        if time.monotonic() - started > EV_DIALOG_SECONDS:
            return False, BLOCKED_EVENT_DIALOG_TIMEOUT
        opts = _event_options_right()
        if not opts:
            return False, "选项区读不到（OCR 空）"
        # 随机（作者 2026-11-29 策略）；用 attempt 打散，避免每次同一项
        idx = _rnd.randrange(len(opts))
        rx, ry, txt = opts[idx]
        log.info("事件选项：第 %d/%d 次尝试，随机选第 %d 项（%r）",
                 attempt, max_tries, idx + 1, txt[:18])
        _send_click_norm(rx, ry)
        time.sleep(0.6)
        # ★ 2026-12-17（实机 09:02「一抹色彩」死循环）：点选项**之后**取一次面板指纹，
        #   等下点完「确定」再比 —— 必须**页面真的变了**（或阶段行恢复）才算确认。
        #   该事件页「确定」在选中行里本来就有（默认选中「深灰色」）⇒ 只看「确定」在不在 = 假成功。
        # ★ 2026-12-14（作者待办「事件选项选中态模板」）：**先看选中态**，再退回文字判据。
        #   选中态判据（`event_select.selected_index`）：右侧面板里出现**白色药丸「确定」**
        #   （实测 196x48、填充 0.92），且它落在被点那一项的 y 区间内。
        #   比只看「确定」两个字更硬：某些界面本来就有「确定」二字（假阳性），
        #   而 OCR 抖动时又会读不到（假阴性 ⇒ 反复重点）。
        try:
            from sr_od.app.div_uni.m7a_port import event_select as _ES

            _frame_ev = _frame_grab()
            _sel_i = _ES.selected_index(_frame_ev, opts) if _frame_ev is not None else -1
            if _sel_i >= 0:
                log.info("事件选项：选中态确认第 %d 项（%s）", _sel_i + 1,
                         _ES.describe(_frame_ev, opts))
        except Exception as _e_sel:               # noqa: BLE001
            log.debug("事件选项：选中态判定失败（忽略）：%s", _e_sel)
        # 选中验证：结构上没有“选中态”可读，用 M7A 同一判据 —— **「确定」出现即可确认**
        if _reveal_event_confirm():
            pos = _find_confirm_point_ref()
            if pos is None:
                return False, "「确定」可见但定位失败"
            _send_click_norm(pos[0] / REF_W, pos[1] / REF_H)
            time.sleep(0.8)
            # ★ 2026-12-17（10:58 冥界航行）成功判据 = **真的离开事件页**（状态机为准）：
            #   旧判据「面板像素差 > 2」会被选项选中金边/光效骗（点确定前后光效收敛本身就 > 2）；
            #   现在的判据：阶段行解析回来（_stage_key 非 None，`_stage_text()` 本身有空串校验），
            #   或界面不再是 event_panel（reward_popup / in_run / …）。
            _moved = False
            _k_after = ""
            try:
                for _try_i in range(3):
                    if _stage_key() is not None:
                        _moved = True
                        break
                    _k_after = _screen_kind()
                    if _k_after not in ("event_options", "event_story", "event_panel"):
                        _moved = True
                        break
                    time.sleep(0.6)
            except Exception as _e_mv:          # noqa: BLE001
                log.debug("事件选项：确认后校验异常（按未变处理）：%s", _e_mv)
                _moved = False
            log.info("事件选项：点「确定」后 界面=%r 阶段=%r ⇒ %s",
                     _k_after, _stage_text(), "已离开事件页" if _moved else "仍在事件页")
            if _moved:
                return True, f"选了第 {idx + 1} 项（{txt[:14]}）"
            log.warning("事件选项：点了第 %d 项并点了「确定」但**页面没变**（面板无差异/阶段行未恢复）⇒ 换一项重试",
                        idx + 1)
            continue
        log.info("事件选项：第 %d 次未露出「确定」⇒ 换一项", attempt)
    return False, BLOCKED_EVENT_OPTION_UNCONFIRMABLE


def _event_story_step() -> bool:
    """**事件剧情文本页推进一步**（★ 2026-12-31 作者裁定 A：事件页拆状态后的 event_story 动作）。

    优先用多判据定位器找按钮（「选择/确定/继续」+ 细长边框 + 唯一性）→ 点它；
    定位不到 ⇒ 点右下「▼」翻页（EVENT_PAGE_NEXT，1920 基准）。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    _loc = None
    try:
        from sr_od.app.div_uni.m7a_port import ui_locate as _UL

        _loc = _UL.locate_event_action()
    except Exception as exc:                      # noqa: BLE001
        log.debug("事件剧情页按钮定位异常：%s", exc)
    if _loc is not None and _loc.ok:
        log.info("事件剧情页按钮定位：%s ⇒ 点 (%d,%d)", "、".join(_loc.evidence), _loc.x, _loc.y)
        auto.click_element_with_pos(((_loc.x - 4, _loc.y - 4), (_loc.x + 4, _loc.y + 4)))
        time.sleep(1.0)
        return True
    x, y = EVENT_PAGE_NEXT
    log.info("事件剧情页 ⇒ 点「▼」翻页 @(%d,%d)", x, y)
    auto.click_element_with_pos(((x - 3, y - 3), (x + 3, y + 3)))
    time.sleep(1.0)
    return True


def _handle_event_ui(max_pages: int = 12) -> bool:
    """把「模拟宇宙 · 事件」页**翻到底**：点 ▼ 翻页；遇选项/确认页点「确定」。

    ★ 2026-11-26 02:0x 手动走通、20:4x 实机验证结构：
        页1..N  ← 右下「▼」(1585,719)
        选项页  ← 选一张 + 「确定」(1703,689)
        结局页  ← 再点 ▼ ⇒ 关闭、阶段行恢复
      之前主循环只等"阶段行恢复"，所以卡在事件页 90 秒被诊断成"卡住"。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    if _handle_choice_page():
        return True

    last_txt = ""
    same = 0
    # ★★ 2026-12-13：画面**连续不动**的轮数（独立于文字是否读得到）。
    #   实测 18:46 事件「猜拳游戏」：正文 OCR 一直返回空 ⇒ `if txt and ...` 永不成立
    #   ⇒ `same` 永远是 0 ⇒ 一直走 else 分支点「▼」(1585,719)，点了 9 次界面纹丝不动。
    #   正确判据：**连续 2 轮画面没变** ⇒ 翻页无效 ⇒ 该走按钮定位（选择/确定）。
    still = 0
    _event_prev_sig = _panel_sig()
    for i in range(max_pages):
        # ★ 2026-12-01：**领奖弹窗**（reward_popup）要先点空白关掉，否则一直挡着。
        if _screen_kind() == "reward_popup":
            log.info("事件页：奖励弹窗 ⇒ 点空白关闭")
            _send_click_norm(0.50, 0.90)
            time.sleep(1.2)
            continue
        if _stage_text():
            log.info("事件页已处理完（阶段行恢复），共 %d 次点击", i)
            _decide("event_page", clicks=i, done=True)
            return True
        # 读右侧正文：翻页无变化 ⇒ 多半停在"选项页"（▼ 点不动），这时点「确定」
        # ★ 2026-11-29 12:2x 提速：先用**像素差**判断画面是否变了（≈5ms），
        #   没变就复用上次读到的正文，省掉一次裁剪 OCR（≈200ms/轮）。
        _sig_now = _panel_sig()
        # 阈值 2.0：正文面板上角色待机抖动 <1，翻页/换文案 >8 ⇒ 能干净区分。
        _changed = (i == 0) or (_sig_diff(_event_prev_sig, _sig_now) > 2.0)
        _event_prev_sig = _sig_now
        still = 0 if _changed else (still + 1)
        if _changed:
            try:
                txt = auto.get_single_line_text(crop=EVENT_CHOICE_CROP, max_retries=1) or ""
            except Exception:                # noqa: BLE001
                txt = ""
        else:
            txt = last_txt
        if txt and txt == last_txt:
            same += 1
        else:
            same = 0
            last_txt = txt
        if same >= 2 or still >= 2:
            if still >= 2:
                log.info("事件页画面连续 %d 轮没变（正文可能读不到）⇒ 按「没变化」处理", still)
            # ★★ 2026-12-13（作者裁决 A + 闸门 ㉖）：先走**多判据按钮定位**。
            #   实测 18:1x 事件「猜拳游戏」：正文读完后右下按钮从「▼」变成「**选择**」，
            #   而旧实现只认「确定」与固定坐标 ⇒ 反复点 ▼ 位置，面板不动、空转 57 秒。
            #   定位器 `ui_locate.locate_event_action()` 要求：区域 + 细长边框形状 +
            #   （文字「选择/确定/继续」或右箭头图标）+ **唯一性**，任一不符就拒点。
            _loc = None
            try:
                from sr_od.app.div_uni.m7a_port import ui_locate as _UL

                _loc = _UL.locate_event_action()
            except Exception as exc:                     # noqa: BLE001
                log.debug("事件按钮定位异常：%s: %s", type(exc).__name__, exc)
            if _loc is not None and _loc.ok:
                log.info("事件页按钮定位：%s ⇒ 点 (%d,%d)", "、".join(_loc.evidence), _loc.x, _loc.y)
                auto.click_element_with_pos(((_loc.x - 4, _loc.y - 4), (_loc.x + 4, _loc.y + 4)))
                time.sleep(1.4)
                same = 0
                last_txt = ""
                continue
            if _loc is not None and _loc.reject:
                log.info("事件页按钮未定位：%s ⇒ 退回旧路径", _loc.reject)
            # ★★ 2026-12-13（作者裁决 A）：**选项优先**。
            #   实测：本页「确定」在选中前**不可见**，而选项用 `❇` 判据能正常读到
            #   （(0.801,0.343) / (0.807,0.568)）。旧顺序把「确定不可见」当成「不是选项页」
            #   ⇒ 去用文案兜底（本事件文案无「获得/星祝福/宇宙碎片」）⇒ 点空。
            #   新顺序：① 有选项 ⇒ 点一项（再等「确定」露出并点掉）
            #           ② 没选项 ⇒ 用定位器找按钮 ③ 都没有 ⇒ 翻页。
            _opts = _event_options_right()
            if _opts:
                log.info("事件页是**选项页**（%d 个选项）⇒ 随机选一项", len(_opts))
                _ok_opt, _why_opt = _event_option_pick()
                if _ok_opt:
                    log.info("事件选项已确认：%s", _why_opt)
                    _decide("event_option", result=_why_opt)
                    still = 0
                    same = 0
                    last_txt = ""
                    continue
                log.warning("事件选项无法确认：%s ⇒ 继续找别的出路", _why_opt)
                _decide("event_option", result=_why_opt)
                if _why_opt and str(_why_opt).startswith("BLOCKED_"):
                    return False
            pos = _find_text_pos("确定")
            # ★ 2026-11-28 15:5x：闭环点击 —— 点完验证"右侧正文变化 / 阶段行恢复"，
            #   否则重试一次（实机曾连点 7 次无效，因为坐标偏了 117px）。
            try:
                _txt_before = txt
                if pos:
                    def _verify_confirm(_t=_txt_before):
                        now = ""
                        try:
                            now = (auto.get_single_line_text(crop=EVENT_CHOICE_CROP, max_retries=1) or "").strip()
                        except Exception as exc:    # noqa: BLE001
                            log.debug('_verify_confirm 忽略异常', exc)
                        if _stage_text():
                            return True, "阶段行已恢复"
                        if now and now != _t:
                            return True, "正文变化"
                        return False, "无变化"
                    _ok = _click_verified("event_confirm", ((pos[0] - 4, pos[1] - 4), (pos[0] + 4, pos[1] + 4)),
                                          _verify_confirm)
                    if _ok:
                        same = 0
                        last_txt = ""
                        time.sleep(0.6)
                        continue
            except Exception as exc:         # noqa: BLE001
                log.warning("闭环点击「确定」异常：%s: %s", type(exc).__name__, exc)
            if pos:
                x, y = pos
                log.info("事件页正文不再变化（%r）⇒ 按文字点「确定」@(%d,%d)", txt[:12], x, y)
                # ★ 2026-12-02（作者评审通过）：选项页 ⇒ **随机选 + 选中验证 + 失败换项**
                #   （旧的 `_click_first_event_option()` 永远点第一个、且不验证是否选中）
                _ok_opt, _why_opt = _event_option_pick()
                if _ok_opt:
                    log.info("事件选项处理完成：%s", _why_opt)
                    same = 0
                    last_txt = ""
                    time.sleep(0.6)
                    continue
                log.warning("事件选项无法确认：%s", _why_opt)
                _decide("event_option", result=_why_opt)
                if _why_opt.startswith("BLOCKED_"):
                    return False
            else:
                x, y = EVENT_PAGE_CONFIRM
                # 2026-11-29 09:2x: 找不到确定文字 => 这是选项页, 点第一个选项
                if _click_first_event_option():
                    time.sleep(1.2)
                    _click_confirm_icon()
                    time.sleep(0.8)
                    continue
                # ---------- fallback 原逻辑 ----------
                log.info("事件页正文不再变化（%r）⇒ 未找到「确定」文字，用兜底坐标 @(%d,%d)",
                         txt[:12], x, y)
            auto.click_element_with_pos(((x - 3, y - 3), (x + 3, y + 3)))
            same = 0
            last_txt = ""
        else:
            x, y = EVENT_PAGE_NEXT
            log.info("事件页翻页（第 %d 次）⇒ 点「▼」@(%d,%d)", i + 1, x, y)
            auto.click_element_with_pos(((x - 3, y - 3), (x + 3, y + 3)))
        time.sleep(1.4)
    _decide("event_page", clicks=max_pages, done=bool(_stage_text()))
    return bool(_stage_text())


#: 站点选择界面（2026-11-26 02:0x 实机取证，1920x1080 基准）
#: 标题区：实测 (0.25,0.16,0.50,0.12) 能稳定读出「选择一张站点卡」
STATION_SELECT_CROP = (0.25, 0.16, 0.50, 0.12)
#: 底部按钮区：读出「重抽」/「确定」也算同一界面（双区域取或，抗 OCR 抖动）
STATION_BOTTOM_CROP = (0.25, 0.85, 0.55, 0.10)
STATION_CARD_POINTS = {                                # 三张卡的中心点
    "精英": (688, 607),
    "战斗": (950, 607),
    "商店": (1208, 607),
}
STATION_CONFIRM = (1158, 964)                          # 「确定」
STATION_REROLL = (742, 964)                            # 「重抽」


def _find_random_door_color():
    """**颜色 + 形状**提「随意门」候选（粉/品红大色块），返回框或 None。

    ★ 2026-11-26 20:3x：模板不跨光照（白天模板在夜景区 8 方向都只有 0.50~0.55 噪声级）。
      而随意门的颜色很特别：**高饱和的粉/品红、面积大、接近矩形**。
      按项目笔记的规矩，**颜色只用来提候选，最终仍由 F 提示标签确认**（`_is_random_door_label`），
      所以误检的代价只是"多走过去一次"，不会乱按 F。
    """
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        shot = auto.screenshot
        if shot is None:
            return None
        frame = np.array(shot)
        if frame.ndim != 3 or frame.shape[2] < 3:
            return None
        bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    except Exception:                        # noqa: BLE001
        return None

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    # 粉/品红：H 145~179、饱和度/亮度都要够（夜景里的门是亮的）
    mask = cv2.inRange(hsv, np.array([145, 90, 90]), np.array([179, 255, 255]))
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w < 60 or h < 80:
            continue
        area = w * h
        if area < 6000:
            continue
        ratio = h / float(w)
        if not (0.6 <= ratio <= 2.4):
            continue
        # 填充率：门基本是实心矩形（避免把零散霓虹灯当门）
        fill = float(cv2.contourArea(c)) / float(area)
        if fill < 0.45:
            continue
        if best is None or area > best[0]:
            best = (area, (x, y, x + w, y + h), fill)
    if best is None:
        return None
    _area, (x1, y1, x2, y2), fill = best
    log.info("颜色候选「粉色矩形」: ((%d,%d),(%d,%d)) 面积=%d 填充率=%.2f",
             x1, y1, x2, y2, _area, fill)
    return ((x1, y1), (x2, y2))


def _find_random_door_visual():
    """**多尺度模板匹配**找「随意门」（远距离可认），返回 ``((x1,y1),(x2,y2))`` 或 None。

    ★ 2026-11-26 03:0x：F 提示只在**近距离**才出现，所以"环视找「随意门」标签"
      在刚打完战斗、离门十几米时必然找不到。门本身很好认（粉门 + 两只眼睛 + V 嘴 + 金边），
      用模板在整帧上多尺度搜一遍，就能在远处锁定它，再走过去按 F。
    """
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_compat import auto

    tpl_path = "assets/m7a/images/screen/divergent_universe/random_door.png"
    try:
        auto.take_screenshot()
        shot = auto.screenshot
        if shot is None:
            return None
        frame = np.array(shot)
        if frame.ndim == 3 and frame.shape[2] == 3:
            gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        else:
            gray = np.array(shot.convert("L"))
    except Exception:                        # noqa: BLE001
        return None
    try:
        import os

        base = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
        tpl = cv2.imread(os.path.join(base, tpl_path), cv2.IMREAD_GRAYSCALE)
    except Exception:                        # noqa: BLE001
        tpl = None
    if tpl is None:
        return None

    best = (0.0, None, None)
    for scale in RANDOM_DOOR_SCALES:
        t = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
            continue
        res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if mx > best[0]:
            best = (mx, loc, t.shape)
    score, loc, shape = best
    if loc is None or score < RANDOM_DOOR_SCORE:
        # 模板不够分（多半是换区域/换光照）⇒ 用颜色+形状兜底提候选
        return _find_random_door_color()
    x1, y1 = int(loc[0]), int(loc[1])
    x2, y2 = x1 + int(shape[1]), y1 + int(shape[0])
    log.info("视觉找到「随意门」: 分数 %.3f @((%d,%d),(%d,%d))", score, x1, y1, x2, y2)
    return ((x1, y1), (x2, y2))


def _is_random_door_label(label: str) -> bool:
    """F 提示标签是不是「随意门」（= 区域出口）。"""
    return "随意门" in (label or "")


def _is_station_select() -> bool:
    """当前是不是「选择下一站 / 选择一张站点卡」界面。"""
    from sr_od.app.div_uni.m7a_compat import auto

    for crop in (STATION_SELECT_CROP, STATION_BOTTOM_CROP):
        try:
            txt = auto.get_single_line_text(crop=crop, max_retries=1) or ""
        except Exception as exc:                    # noqa: BLE001
            log.debug('_is_station_select 跳过异常项', exc)
            continue
        if ("站点卡" in txt) or ("选择下一站" in txt) or ("重抽" in txt):
            return True
    return False


def _find_random_door(self, max_turns: int = 8, deg: float = 45.0) -> bool:
    """原地环视找出口：**F 提示标签为「随意门」**即命中。

    ★ 2026-11-26 02:0x 定案：出口就是一扇**粉色带眼睛的「随意门」**，站在门前
      F 提示的文字标签直接写着「随意门」。这比 YOLO 门框可靠得多
      （YOLO 会把装饰门/台座也框成门，我们为此浪费了数小时）。
    """
    # ★ 2026-11-26 02:4x 实机修正：视觉匹配原来只在**当前朝向**试一次，
    #   而门常在侧后方 ⇒ 必须**每个方向都试视觉**，再看 F 标签（近处兜底）。
    for i in range(max_turns):
        box = _any_door_box(self)
        if box is not None:
            log.info("第 %d/%d 个方向**视觉**命中随意门 ⇒ 转身走过去（F 标签为闸门）",
                     i + 1, max_turns)
            _turn_to_door(box, max_steps=3)
            if _approach_door_checked(self, box, None, max_seconds=20.0):
                _decide("find_door", ok=True, path="visual", box=box)
                return True
            log.info("该候选接近后没确认「随意门」⇒ 拉黑，继续环视")
            _mark_ev(box)
            continue
        if _f_prompt_stable(2, 0.12):
            lab = _prompt_label()
            if _is_random_door_label(lab):
                log.info("第 %d/%d 个方向看到「%s」⇒ 按 F 进门", i + 1, max_turns, lab)
                _decide("find_door", ok=True, path="label", label=lab)
                return _press_f_series(None)
        _turn_ctx("after_battle_find_door", "search", deg / 120.0)          # 一次约 45°
        time.sleep(0.25)
    log.info("环视 %d 个方向没找到「随意门」标签", max_turns)
    _decide("find_door", ok=False, turns=max_turns)
    return False



def _find_random_door(self, max_turns: int = 8, deg: float = 45.0) -> bool:
    """原地环视找出口：**F 提示标签为「随意门」**即命中。

    ★ 2026-11-26 02:0x 定案：出口就是一扇**粉色带眼睛的「随意门」**，站在门前
      F 提示的文字标签直接写着「随意门」。这比 YOLO 门框可靠得多
      （YOLO 会把装饰门/台座也框成门，我们为此浪费了数小时）。
    """
    # ★ 2026-11-26 02:4x 实机修正：视觉匹配原来只在**当前朝向**试一次，
    #   而门常在侧后方 ⇒ 必须**每个方向都试视觉**，再看 F 标签（近处兜底）。
    for i in range(max_turns):
        box = _any_door_box(self)
        if box is not None:
            log.info("第 %d/%d 个方向**视觉**命中随意门 ⇒ 转身走过去（F 标签为闸门）",
                     i + 1, max_turns)
            _turn_to_door(box, max_steps=3)
            if _approach_door_checked(self, box, None, max_seconds=20.0):
                _decide("find_door", ok=True, path="visual", box=box)
                return True
            log.info("该候选接近后没确认「随意门」⇒ 拉黑，继续环视")
            _mark_ev(box)
            continue
        if _f_prompt_stable(2, 0.12):
            lab = _prompt_label()
            if _is_random_door_label(lab):
                log.info("第 %d/%d 个方向看到「%s」⇒ 按 F 进门", i + 1, max_turns, lab)
                _decide("find_door", ok=True, path="label", label=lab)
                return _press_f_series(None)
        _turn_ctx("after_battle_find_door", "search", deg / 120.0)          # 一次约 45°
        time.sleep(0.25)
    log.info("环视 %d 个方向没找到「随意门」标签", max_turns)
    _decide("find_door", ok=False, turns=max_turns)
    return False


#: 站点卡面文字带里常见的**非区域类型**短词（标签/OCR 噪声）—— 2026-12-21 run47 实测 '等级'、'm'
#:   会在「清单外文字」告警里误报；单字符（m/V 之类）直接按长度过滤。
_STATION_CARD_NOISE = frozenset({"等级", "等级上限", "推荐等级"})


def _station_cards_from_rows(rows) -> list:
    """从 OCR 行里读出**站点卡的名字**：``[(name, rx, ry), ...]``（按 x 从左到右）。

    ★ 2026-12-14（事故）：`_pick_station` 原来**根本不读卡面**，用
      `STATION_CARD_POINTS = {"精英": (688,607), "战斗": (950,607), "商店": (1208,607)}`
      把三个坐标依次点一遍（最后一次点击生效）⇒ 抽到哪张算哪张 —— 这就是
      2/13 为什么会进「冒险」（清单里压根没有冒险，根本没参考清单）。

    卡名带在卡面下方（实测「祝福」页同一版式：三张卡 x≈0.25/0.50/0.75，名字 y≈0.47）。
    这里只取**中间那一条带**的名字，避免把描述正文当卡名。
    """
    from sr_od.app.div_uni.m7a_port import station_policy as _SP
    from sr_od.app.div_uni.m7a_port.ocr_text import normalize as _nrm

    out = []
    names = tuple(_SP.ALL_STATIONS)
    for (txt, rx, ry) in (rows or []):
        t = _nrm(txt or "")
        if not t:
            continue
        if not (0.55 <= ry <= 0.80):          # 卡面文字带（实测 0.70）
            continue
        if not (0.18 <= rx <= 0.82):          # 三张卡所在横向范围
            continue
        for nm in names:
            if nm and nm in t:
                out.append((nm, rx, ry))
                break
    out.sort(key=lambda r: r[1])
    # ★ 2026-12-14（FMEA M6）：**表外类型告警** —— 卡面文字带里有些短词不是清单里的类型
    #   （比如当年还没登记的「冒险」）⇒ 记一条 WARNING，方便第一时间发现表漏了。
    try:
        _seen_names = {c[0] for c in out}
        _odd = []
        for (txt, rx, ry) in (rows or []):
            t2 = _nrm(txt or "").strip()
            if not t2 or len(t2) > 4 or len(t2) <= 1:
                continue
            # ★ 2026-12-21（run48 实机 ×11）：纯 ASCII 碎片（'mm'/'PEL'/'FEL'/'PELF' —— OCR 把卡面等级标签读断）
            #   不是区域类型；区域名全是中文 ⇒ 非中文一律不算「清单外的文字」。
            if not any("\u4e00" <= ch <= "\u9fff" for ch in t2):
                continue
            if t2 in _STATION_CARD_NOISE:
                continue
            if not (0.55 <= ry <= 0.80) or not (0.18 <= rx <= 0.82):
                continue
            if any(t2 == nm or nm in t2 for nm in _seen_names):
                continue
            if any(ch.isdigit() for ch in t2):
                continue
            if t2 not in _odd:
                _odd.append(t2)
        if _odd:
            log.warning("站点卡：卡面带里有**清单外的文字** %r ⇒ 可能是新的区域类型，"
                        "先登记进 station_policy.ALL_STATIONS", _odd)
    except Exception:          # noqa: BLE001
        pass
    return out



def _door_box_plausible(box, frame_w: int = 0, frame_h: int = 0) -> bool:
    """门框是否落在**合理画面区域**（只排除明显不可能的，不排除贴边）。

    ★ 2026-11-29 17:5x 两次校准：
      · 第一次（贴边即拒）**过度严格**：走近门时门框会顶到画面下沿，被误杀；
      · 实测要拒的是：右下角 HUD 图块 `((3545,1944),(3839,2159))`、顶边条 `((2445,0),(2742,394))`。
    ⇒ 判据改成**只看中心**：中心落在右侧队伍栏（x>82%）或底部技能栏（y>88%）才拒。
    """
    if not box:
        return False
    (x1, y1), (x2, y2) = box
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return False
    w = float(frame_w) or 3840.0
    h = float(frame_h) or 2160.0
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    if cx > 0.82 * w:
        return False
    if cy > 0.88 * h:
        return False
    if cy < 0.06 * h:
        return False
    return True


def _left_click_at(x: int, y: int) -> bool:
    """左键点击 (x, y)（原生坐标）。ruff F821 报出多处调用但从未定义 ⇒ 补上。

    ★ 2026-11-29 12:1x：ruff 静态检查发现 `_left_click_at` / `_click` 被调用但**不存在**，
      调用处都在 try/except 里 ⇒ NameError 被吞掉，表现为"点了没反应"。
    """
    return _sendinput_click(x, y)


def _sendinput_click(x: int, y: int) -> bool:
    """用 **SendInput 前台点击**（不是控制器后台消息）点一下。

    ★ 2026-11-29 11:0x 实测（wincu 三次实验）：
        · 控制器 click  → **不选中**（能 hover 但不能点选）
        · wincu SendInput → **立刻选中**，并弹出「确定」
      这与 AGENTS.md 的判据一致：能截图、点不动 ⇒ 输入通路问题。
    ★ 2026-12-22（作者实机：选「确认」连点多次无反应）：原实现 down/up 调的其实是
      ``user32.mouse_event``（只是函数名叫 SendInput）—— 仓库已有结论「星铁吞 mouse_event
      合成的点击」。现在改为真的 SendInput：委托已验证的 ``_send_click_norm``
      （SetCursorPos + SendInput 按下 → 0.05s → 抬起，坐标按当前帧分辨率折算）。
    """
    _obs_invalidate()          # ★ P1：发过输入 ⇒ 观测快照作废（动作后必须重抓）
    try:
        try:                                 # L9：发输入前必须确认前台
            _ensure_foreground()
        except Exception:                    # noqa: BLE001
            pass
        _f = _frame_grab()
        if _f is None:
            log.warning("SendInput 点击失败：没有当前帧（拿不到分辨率）")
            return False
        return bool(_send_click_norm(float(x) / float(_f.shape[1]),
                                     float(y) / float(_f.shape[0])))
    except Exception as exc:                 # noqa: BLE001
        log.warning("SendInput 点击失败：%s", exc)
        return False


def _click_first_event_option() -> bool:
    """事件页是**选项页**时，点第一个选项。

    ★ 2026-11-29 09:3x（作者给了实图）：页面是两块选项卡，例如
        「独自打靶。 获得150宇宙碎片，小概率增进技艺。」
        「找人陪练。 获得2个1星祝福，小概率增进技艺。」
      ⇒ 只要有 ≥2 条含「获得」的行，就说明是选项页；点**最上面那条**的中心。
      （点完通常出现「确定」；由 `_click_confirm_icon`/文字确定兜底处理）
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        auto.perform_ocr()
    except Exception:                        # noqa: BLE001
        return False
    cands = []
    for b, (txt, sc) in (auto.ocr_result or []):
        t = txt or ""
        if "获得" not in t and "星祝福" not in t and "宇宙碎片" not in t:
            continue
        try:
            tl, br = auto.calculate_text_position(b, False)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_click_first_event_option 跳过异常项', exc)
            continue
        cands.append(((tl[1] + br[1]) // 2, (tl[0] + br[0]) // 2, t[:20]))
    if len(cands) < 2:
        return False
    cands.sort()
    y, x, txt = cands[0]
    # ★ 2026-11-29 10:4x（作者指出鼠标位置不对）：OCR 坐标是 **1920 归一化空间**，
    #   而点击要传给控制器的原生坐标 ⇒ 必须 ×(帧宽/1920)。r56 实测点到了画面左下空白处。
    # ★ 2026-11-29 10:5x（作者：OCR 还是 1080，应该改）：
    #   `_frame_grab()` 返回的是**归一化 1080 帧**（宽 1920 ⇒ 上一步算出 ×1.00，等于没换算），
    #   而点击要原生坐标 ⇒ 系数必须取**窗口/原生的比例** `_native_scale()`（4K 下 = 2.0）。
    try:
        _k = _native_scale() or 1.0
    except Exception:                        # noqa: BLE001
        _k = 1.0
    x = int(round(x * _k))
    y = int(round(y * _k))
    log.info("选项页：点第一个选项 @(%d, %d)  %r（坐标×%.2f）", x, y, txt, _k)
    _decide("event_option", x=x, y=y, text=txt)
    # ★ 2026-11-29 11:0x：控制器点击**选不中**（实测只能 hover），必须走 SendInput。
    ok = _sendinput_click(x, y)
    if not ok:
        try:
            _left_click_at(x, y)
        except Exception:                    # noqa: BLE001
            return False
    # 选中后卡片右下会弹「确定」（实测 4K 约 (3417, 988)）；点它完成选择
    time.sleep(0.7)
    fx, fy = int(x + 289 * _k), int(y + 96 * _k)
    log.info("选项已选中 ⇒ 点「确定」@(%d, %d)", fx, fy)
    _decide("event_confirm_click", x=fx, y=fy)
    _sendinput_click(fx, fy)
    time.sleep(0.8)
    return True


def _click_confirm_icon(margin: float = 0.85) -> bool:
    """找「确定」**图标**并点它（M7A 的 `confirm.jpg` + `mask_event.jpg` 思路）。

    ★ 2026-11-29 09:2x：事件页有的"确定"是**图标**不是文字（r54 实测：正文停在
      「找人陪练。」，代码找「确定」文字找不到 ⇒ 死点写死坐标 (1703,806) ⇒ 卡死）。
      M7A（simul.py:624）用的是模板 `confirm` + 掩膜，阈值 0.965。
      这里改成：把 `assets/m7a/images/zh_CN/base/confirm.png` 按帧尺度缩放，
      在下半屏右侧搜索，命中就点中心。

    返回 True 表示点了。
    """
    import cv2
    import numpy as np
    from pathlib import Path

    from sr_od.app.div_uni.m7a_compat import auto

    root = Path(__file__).resolve().parents[5]
    tpl_p = root / "assets" / "m7a" / "images" / "zh_CN" / "base" / "confirm.png"
    if not tpl_p.is_file():
        return False
    tpl = cv2.imread(str(tpl_p), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return False
    frame = _frame_grab()
    if frame is None:
        return False
    fh, fw = frame.shape[:2]
    k = fw / 1920.0
    t = cv2.resize(tpl, (max(8, int(round(tpl.shape[1] * k))),
                         max(8, int(round(tpl.shape[0] * k)))), interpolation=cv2.INTER_AREA)
    y0 = int(fh * 0.55)
    roi = cv2.cvtColor(frame[y0:fh, int(fw * 0.45):fw], cv2.COLOR_BGR2GRAY)
    if t.shape[0] >= roi.shape[0] or t.shape[1] >= roi.shape[1]:
        return False
    res = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(res)
    if mx < margin:
        return False
    cx = int(fw * 0.45) + loc[0] + t.shape[1] // 2
    cy = y0 + loc[1] + t.shape[0] // 2
    log.info("确定图标命中（%.3f）⇒ 点击 (%d, %d)", mx, cx, cy)
    _decide("event_confirm_icon", score=round(float(mx), 3))
    # 2026-11-29 12:3x 审查发现1：auto 无 click 方法 ⇒ 原本恒 no-op，已删；
    #   这里统一走 _left_click_at（SendInput，原生坐标）。
    try:
        _left_click_at(cx, cy)
    except Exception as exc:                        # noqa: BLE001
        log.debug('_click_confirm_icon 忽略异常', exc)
    return True


def _door_sig(box):
    """门的**位置签名**（同一扇门去重/记忆用）。

    ★ 2026-11-28 23:2x：之前 `_door_sig` 只存在于某个函数体内部（`inspect` 查
      `getattr(runner, "_door_sig")` 为 None ⇒ 模块级不存在），于是 `exit_candidates`
      调用它时抛 `NameError`，log 里反复出现 `exit_candidates 异常: name '_door_sig' is not defined`。
      这里补一个**模块级**实现（坐标按 100px 量化，够用来判"是不是同一扇门"）。
    """
    if not box:
        return None
    (x1, y1), (x2, y2) = box
    return (int(round((x1 + x2) / 2 / 100.0) * 100),
            int(round((y1 + y2) / 2 / 100.0) * 100))


def _door_width(box) -> int:
    """门框像素宽度（拿不到返回 0）——用于对照录像标定的 F 提示门槛。"""
    if not box:
        return 0
    try:
        return int(box[1][0] - box[0][0])
    except Exception:                        # noqa: BLE001
        return 0


def _unstick_jiggle(tries: int = 3) -> bool:
    """卡住时的**脱困抖动**（照抄 M7A `forward_until` 的 d→w→a）。

    M7A 原码：

        else:                       # 走到 F 提示附近却动不了
            press('d', 0.2); keyDown('w'); 0.5s; keyUp('w'); press('a', 0.2)

    用途：贴着花坛/栏杆/墙角时，直走被挡；侧一下再往前顶、再侧回来，就能蹭过去。
    每次抖动后用**相位相关**确认画面真的平移了（`_walk_checked` 内部判），
    确认动过就返回 True。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    for i in range(max(1, tries)):
        before = _frame_grab()
        auto.press_key_down("d")
        time.sleep(0.2)
        auto.press_key_up("d")
        moved = _walk_checked(0.5, sprint=False)      # 往前顶
        auto.press_key_down("a")
        time.sleep(0.2)
        auto.press_key_up("a")
        after = _frame_grab()
        if moved or (before is not None and after is not None and _moved(before, after)):
            _decide("unstick", phase="ok", attempt=i + 1)
            log.info("脱困抖动第 %d 次生效（d0.2→w0.5→a0.2）", i + 1)
            return True
        _decide("unstick", phase="retry", attempt=i + 1)
    log.info("脱困抖动 %d 次仍没动", tries)
    return False


def _approach_door_checked(self, box, key0=None, max_seconds: float = 20.0) -> bool:
    """走向门候选，**按 F 之前先读标签确认是「随意门」**。

    ★ 2026-11-26 03:1x：原来 ``_walk_into_door`` 见到 F 提示就按，结果在造物调试台/事件前
      也按了（白白开面板）。这里把"按 F"这一步用标签闸住：
        标签含「随意门」⇒ 按 F（成功返回 True）
        标签是「造物调试台」/「事件」⇒ **不按**，直接返回 False（交给各自流程）
        标签读不出 ⇒ 按一次兜底（沿用低频单次 + 冷却）
    """
    key0 = key0 if key0 is not None else _stage_key()

    def advanced() -> bool:
        k = _stage_key()
        return k is not None and key0 is not None and k != key0

    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        if _f_prompt_stable(2, 0.1):
            lab = _prompt_label()
            if _is_random_door_label(lab):
                log.info("标签确认「%s」⇒ 按 F 进门", lab)
                _decide("approach_door", result="label_ok", label=lab)
                return _press_f_series(key0)
            if _is_craft_device(lab):
                log.info("标签是「%s」（台座）⇒ 不按", lab)
                _decide("approach_door", result="craft_device", label=lab)
                return False
            if lab and ("事件" in lab):
                log.info("标签是事件「%s」⇒ 不按（交给事件流程）", lab)
                _decide("approach_door", result="event", label=lab)
                return False
            log.info("标签读不出（%r）⇒ 按一次 F 兜底", lab)
            return _press_f_series(key0)
        # ★ 用**统一判据**（含 YOLO 候选）—— 原来只试 `_door_box`，它常返回 None，
        #   于是既不转向也不纠偏，只能顶着花坛盲走 20 秒。
        b = _any_door_box(self) or box
        if b is not None:
            _turn_to_door(b, max_steps=1)
        if not _walk_checked(0.5, sprint=True):
            # 走不动 ⇒ 先按 M7A 的 d→w→a 抖动脱困；抖动也无效再判"门不对"
            if not _unstick_jiggle():
                _decide("approach_door", result="blocked", width=_door_width(b))
                log.info("接近门候选被挡且抖动脱困失败 ⇒ 放弃")
                return False
        if advanced():
            log.info("走向门候选途中阶段已推进")
            return True
    log.info("接近门候选 %.0f 秒未成功", max_seconds)
    _receipt({"kind": "approach_door", "box": box, "width": _door_width(box)},
             f"walk {max_seconds:.0f}s", {"advanced": advanced()}, "blocked")
    return advanced()


def _try_door_candidates(self, max_tries: int = 4, max_seconds: float = 18.0) -> bool:
    """**逐个门候选尝试**：走过去 → 标签确认「随意门」→ 按 F；否则后退 + 拉黑。

    为夜景区那种"远处认不出门、但 YOLO 能给候选"的情况设计：
    YOLO 的框可能套在装饰门/台座上，所以**最终判定一律用 F 提示标签**。
    """
    key0 = _stage_key()
    for i in range(max_tries):
        k = _stage_key()
        if k is not None and key0 is not None and k != key0:
            log.info("阶段已推进 ⇒ 门进对了")
            _decide("door_candidate", round=i + 1, result="stage_changed")
            return True
        box = _door_box(self)
        if box is None:
            log.info("第 %d/%d 轮：视野里没有门候选 ⇒ 转 45° 再找", i + 1, max_tries)
            for _ in range(5):
                _turn_step("after_battle_find_door", "search")   # 5×9° ≈ 45°
            time.sleep(0.25)
            continue
        if _ev_handled(box):
            log.info("第 %d/%d 轮：这扇门候选试过了（拉黑中）⇒ 转开", i + 1, max_tries)
            for _ in range(5):
                _turn_step("after_battle_find_door", "search")   # 5×9° ≈ 45°
            time.sleep(0.25)
            continue
        log.info("第 %d/%d 轮：走向门候选 %r", i + 1, max_tries, box)
        _decide("door_candidate", round=i + 1, result="approach", box=box)
        _turn_to_door(box, max_steps=3)
        ok = _approach_door_checked(self, box, key0, max_seconds=max_seconds)
        if ok:
            return True
        # 没成：拉黑这扇，后退离开，避免每一轮都撞同一扇
        _mark_ev(box)
        _decide("door_candidate", round=i + 1, result="rejected", box=box)
        _back_off_door(self, seconds=3.0)
    return False


def _back_off_door(self, seconds: float = 4.0) -> bool:
    """进不去的门（多半是装饰门）：**转身 180° 再走开几秒**。

    ★ 2026-11-25 19:5x 实机（debug/r2c_last.png）：角色贴着 ZZZ 装饰门一直顶门 ——
      门签名 (755,600,820) 几分钟不变、扫场全在"受阻"，因为每次扫场又把它对准那扇门。
      只转 120° 仍会在门附近打转；必须转身 + 走开，物理上离开那块地方。
    """
    # ★ 2026-11-29 21:0x（作者裁定 A）：贴着装饰门**不掉头**，直接重置位置。
    log.info("贴着装饰门 ⇒ 直接重置位置（不再掉头 180°）")
    try:
        _reset_position_closed(timeout=90.0)
    except Exception as exc:                 # noqa: BLE001
        log.warning("装饰门脱困：重置异常 %s: %s", type(exc).__name__, exc)
    time.sleep(0.3)
    # ★ 2026-11-28 18:0x（审计 ① 项）：原来"走完就算走开了"，没有任何验证。
    #   实测存在"转身后仍贴门、几秒后又被扫场对准同一扇门"的情形 ⇒ 必须验"真的动了"。
    moved = _walk_checked(seconds, sprint=True)
    _receipt({"kind": "back_off_door", "seconds": seconds},
             "turn 180° + walk", {"moved": moved},
             "success" if moved else "blocked")
    if not moved:
        log.info("后退离开没走动（画面没平移）⇒ 可能仍贴着门，交给调用方换策略")
    return moved


def _approach_target(self, box_fn, max_seconds: float = 20.0, key0=None) -> bool:
    """**分段接近**目标：每轮重新瞄准 + 前进 0.5 秒 + 被挡转向绕障 + F 提示即按。

    ★ 2026-11-25 18:30 定性（`debug/evbox_frame.png`）：铸造区的「造物调试台」在**街对面墙上**，
      角色这边隔着栏杆/花坛 ⇒ "瞄准一次 + 直走 14 秒"会被挡停（实机 14 分钟 0 推进）。
      本函数按 0.5 秒一小段推进，**每段都重新瞄准**目标框；用画面指纹（``_screen_sig``）
      判断"到底有没有走动"，连续 3 段几乎无变化 ⇒ 判定被挡 ⇒ 转 ±35°（左右交替）绕障后继续。

    :param box_fn: 无参回调，返回目标框 ``((x1,y1),(x2,y2))`` 或 ``None``（每段都会重新调用）
    :param max_seconds: 总预算
    :param key0: 阶段键基准（不传则自己取）
    :return: 是否"成功了"（出现 F 并按下生效 / 阶段已推进）
    """
    key0 = key0 if key0 is not None else _stage_key()

    def advanced() -> bool:
        k = _stage_key()
        return k is not None and key0 is not None and k != key0

    def f_prompt() -> bool:
        return _f_prompt()

    deadline = time.monotonic() + max_seconds
    blocked = 0
    turn_times = 0
    turn_dir = 1.0
    prev = _screen_sig()
    aim = 0
    MAX_TURNS = 12          # 绕障转向上限：转太多次说明这块地形过不去，别再耗时间
    MIN_STEP = 0.02         # 最小步长：万一 _walk 立刻返回（异常/打桩），别把循环打成死转
    while time.monotonic() < deadline:
        if f_prompt():
            log.info("接近目标：看到 F 提示 ⇒ 按一次 F（已瞄准 %d 次，转向 %d 次）", aim, turn_times)
            if _press_f_series(key0):
                return True
            time.sleep(0.8)
            continue
        try:
            box = box_fn()
        except Exception:                     # noqa: BLE001
            box = None
        if box:
            _turn_to_door(box, max_steps=1)
            aim += 1
        _walk(0.5, sprint=True, stop_on_enemy=False)
        time.sleep(MIN_STEP)
        if advanced():
            log.info("接近目标：阶段已推进（瞄准 %d 次 / 转向 %d 次）", aim, turn_times)
            return True
        sig = _screen_sig()
        diff = _sig_diff(prev, sig)
        prev = sig
        if diff < 1.5:
            blocked += 1
            log.info("接近目标：这一小段几乎没动（diff=%.2f，连续 %d）", diff, blocked)
            if blocked >= 3:
                turn_times += 1
                log.info("接近目标：判定被挡 ⇒ 转向约 35° 绕障（第 %d 次，方向 %s）",
                         turn_times, "右" if turn_dir > 0 else "左")
                _turn_step("door_in_view_center", "fine", sign=turn_dir)
                turn_dir = -turn_dir
                blocked = 0
                prev = _screen_sig()
                if turn_times >= MAX_TURNS:
                    log.warning("接近目标：已转向 %d 次仍被挡 ⇒ 放弃（这块地形过不去）", turn_times)
                    break
        else:
            blocked = 0
    log.warning("接近目标 %.0f 秒未成（瞄准 %d 次 / 转向 %d 次）", max_seconds, aim, turn_times)
    return advanced()


#: 事件枚举：候选贴边时补帧的角度（FINE 微调，绝不用 SEARCH 转大圈）
_EV_PROBE_DEG = 15.0
#: 事件枚举最多补几次帧（作者 2026-11-29：事件在前面排成一行，一般一帧就够）
_EV_PROBE_MAX = 2
#: 互动对话：最多点几步 / 最多等多少秒（防止死循环）
_EV_DIALOG_STEPS = 20
_EV_DIALOG_SECONDS = 60.0
#: 事件"背面"时允许的重置次数（**整个区域合计**，作者 2026-11-29 裁定 A）
#: 作者口径：「不绕，这种绕还得花时间还不一定能走对，不如直接重置位置到正面」
_EV_RESET_MAX = 1


def _interact_candidates_sorted(self):
    """取当前帧的事件候选，按**从左到右**排序（作者 2026-11-29 定的处理顺序）。"""
    try:
        evs = _interact_candidates(self) or []
    except Exception as exc:                     # noqa: BLE001
        log.warning("事件枚举：检测异常 %s: %s", type(exc).__name__, exc)
        return []
    return sorted(evs, key=lambda b: (b[0][0] + b[1][0]) / 2.0)


_EV_TITLE_MASK: dict = {}


def _find_event_titles(bgr=None, boxes=None):
    """**事件标题牌检测**（照抄 M7A `utils/diver/utils.py::get_text_position`）。

    作者 2026-11-30 定：把这段"检测"抄过来，作为本区域**事件数量**的依据。

    原理（M7A 原注释与代码）：
      · 事件上方浮着「黑底白字」的标题牌，进区域后一段时间内可见，之后会淡出；
      · 只在**屏幕最上面 497px 条带**里找；
      · 找"纯白像素" ∩ "黑色底" ⇒ 剩下标题牌上的白字；
      · 用两张 mask 图（`event_mask.jpg` / `event_mask_clean.jpg`）扣掉固定 UI（血条/称号等）；
      · 膨胀(8×55)+腐蚀(6×40)×2 把字连成块；只要扁长块(h≤22)。
    ★ 2026-12-20（作者裁定 A）**画框锚定 + 黑底阈值 21∪40 并集**：
      · 事件名一定浮在**画框正上方** ⇒ 传了 `boxes`（`event_templates.find_event_boxes`
        返回的 4K 参考空间框）时，只留「x 落在某框 x 范围、y 在某框顶边之上」的候选
        （事件选项页白字等假阳性被排掉）；
      · 同时跑 mx<21 与 mx<40 两档并集（深蓝建筑上的标题牌 0096/0137 原本漏检）；
      · **没 boxes 时回退旧行为**（只 21 档、不筛）—— 有些正样本 YOLO 没框（3/22）。
      离线：event_title 46 帧 44/46 → 46/46；420 帧抽样 vs 旧 +2 真标题 / −7 假阳性。
    返回：标题牌中心点列表 [(cx, cy)]，**参考空间（4K）坐标**（作者 2026-12-02：
           「所有参考空间都改成 4K」）。内部仍按 M7A 的 1920 尺度做检测，出口 ×k 换算一次。
    """
    import cv2
    import numpy as np
    from pathlib import Path

    if bgr is None:
        bgr = _frame_grab()
    if bgr is None:
        return []
    base = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "du_4k"
    if not _EV_TITLE_MASK:
        for key, fn in (("normal", "event_mask.jpg"), ("clean", "event_mask_clean.jpg")):
            p = base / fn
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            _EV_TITLE_MASK[key] = (img > 70) if img is not None else None
        if _EV_TITLE_MASK.get("normal") is None or _EV_TITLE_MASK.get("clean") is None:
            log.warning("事件标题牌：mask 图缺失（%s/event_mask*.jpg）⇒ 跳过标题检测", base)
            return []

    # 统一到 1920 宽的归一化坐标（M7A 的 mask 是 1920×1080 的）
    h0, w0 = bgr.shape[:2]
    if w0 != 1920:
        bgr = cv2.resize(bgr, (1920, int(round(h0 * 1920.0 / w0))), interpolation=cv2.INTER_AREA)
    # ★ 2026-12-01（作者裁定 A）：**排除右侧固定 UI 区**。
    #   实测假阳性：队伍栏的角色名「大丽花」（x=1749/1920 = 91%）被当成事件标题牌 ——
    #   它同样是"黑底纯白字 + 扁长块"，本条判据没有语义，只能靠位置排除。
    #   右侧 UI（状态效果/角色名/延迟）一律在 86% 宽之后。
    _TITLE_UI_X0 = int(0.86 * 1920)
    scr = bgr[:497]
    m_normal = _EV_TITLE_MASK["normal"]

    def _at_darkness(thr):
        """某一档「黑底」阈值（mx<thr）下的标题牌候选（1920 空间）。"""
        mask = np.zeros((497, scr.shape[1]), dtype=np.uint8)
        mask_zero = np.zeros((497, scr.shape[1]), dtype=np.uint8)
        mx = scr.max(axis=-1).astype("int16")
        mn = scr.min(axis=-1).astype("int16")
        flat = (mx - mn) < 3
        mask[flat & (mx > 247)] = 255
        mask_zero[flat & (mx < thr)] = 255
        mask_zero = cv2.dilate(mask_zero, np.ones((10, 30), np.uint8), iterations=1)
        mask &= mask_zero
        if m_normal is not None:
            hh = min(m_normal.shape[0], mask.shape[0])
            mask[:hh][m_normal[:hh]] = 0
        mask = cv2.dilate(mask, np.ones((8, 55), np.uint8), iterations=1)
        mask = cv2.erode(mask, np.ones((6, 40), np.uint8), iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best_area, best_y = 0, None
        for cnt in contours:
            _x, y, w, h = cv2.boundingRect(cnt)
            if h > 22:
                continue
            if best_area < w * h:
                best_area, best_y = w * h, y
        if best_area < 4 or best_y is None:
            return []
        cand = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h >= 4 and abs(y - best_y) < 20:
                cand.append((x + w // 2, y + h // 2))
        # 排除右侧固定 UI 区
        return [(x, y) for (x, y) in cand if int(x) < _TITLE_UI_X0]

    _thrs = (21, 40) if boxes else (21,)
    _cand1920 = []
    for _thr in _thrs:
        for (x, y) in _at_darkness(_thr):
            if all(abs(x - x0) > 60 or abs(y - y0) > 25 for (x0, y0) in _cand1920):
                _cand1920.append((x, y))
    # ★ 2026-12-02（作者裁定）：出口统一换算到**参考空间（4K）**，全链路一个空间。
    #   原来返回 1920，调用方要么忘记换算（实战事故），要么各写一次 ×2（重复实现）。
    _k_title = REF_W / 1920.0
    out = [(int(round(x * _k_title)), int(round(y * _k_title))) for (x, y) in _cand1920]
    out.sort()
    if boxes:
        _keep = []
        for (x, y) in out:
            for b in boxes:
                try:
                    _x1, _y1 = int(b[0][0]), int(b[0][1])
                    _x2 = int(b[1][0])
                except Exception:            # noqa: BLE001
                    continue
                if min(_x1, _x2) <= x <= max(_x1, _x2) and y < _y1:
                    _keep.append((x, y))
                    break
        out = _keep
    if len(out) == 2 and out[1][0] - out[0][0] < 150:
        out = [((out[0][0] + out[1][0]) // 2, out[0][1])]
    return out


def _enumerate_events(self):
    """**完整枚举**当前区域的事件（作者 I11 规格）。

    ★ 为什么需要：单帧检测只覆盖当前视野；区域里可能有 1~3 个事件（数量不固定，无法预设），
      只拍一帧可能漏掉贴边的那几个。所以：
        ① 先拍一帧，按从左到右排序；
        ② 若**有候选贴着画面左右边缘**（cx<10% 或 >90%），说明可能被裁掉 ⇒
           用 **FINE ±15°** 微调后补拍一帧（最多补 `_EV_PROBE_MAX` 次，绝不转大圈）；
        ③ 各帧候选按【世界方位】去重（方位差 ≤10° 且高度差 ≤15%）。
    """
    frame = _frame_grab()
    fw = frame.shape[1] if frame is not None else 3840
    collected: list[tuple[float, float, tuple]] = []   # (世界方位角, 高度, box)

    def _add(boxes, cam_deg: float):
        for b in boxes:
            cx = (b[0][0] + b[1][0]) / 2.0
            # 屏幕偏移 → 角度：按"整幅 ≈ 120°"的既有换算（_turn_camera 同款）
            off_deg = (cx / fw - 0.5) * 120.0
            bearing = cam_deg + off_deg
            h = float(b[1][1])
            dup = False
            for (b2, h2, _b) in collected:
                if abs(((bearing - b2 + 180) % 360) - 180) <= 10.0 and abs(h - h2) <= 0.15 * max(h, h2, 1.0):
                    dup = True
                    break
            if not dup:
                collected.append((bearing, h, b))

    # ★★ 作者 2026-11-30 定：用 M7A 的**事件标题牌检测**作为本区域**事件数量**的依据。
    # ★ 2026-12-20（作者裁定 A）：标题牌改「画框锚定」⇒ 先算画框候选再找标题；
    #   没框时 `_find_event_titles` 自动回退旧行为（只 21 档、不筛）。
    boxes = _interact_candidates_sorted(self)
    _rec_titles_frame = _frame_grab()
    try:
        from sr_od.app.div_uni.m7a_port import recorder as _rec

        _rec.record("event_scan", _rec_titles_frame,
                    titles=[int(x) for x, _y in (_find_event_titles(bgr=_rec_titles_frame, boxes=boxes) or [])])
    except Exception:                        # noqa: BLE001
        pass
    _titles = _find_event_titles(boxes=boxes)
    _decide("event_titles", n=len(_titles), xs=[int(t[0]) for t in _titles])
    if _titles:
        log.info("事件标题牌：检出 %d 个（x=%s）⇒ 本区域事件数量以它为准",
                 len(_titles), [int(t[0]) for t in _titles])
    else:
        log.info("事件标题牌：没看到（可能已淡出或在背面）⇒ 退回模型框检测")

    cam = 0.0
    try:                                     # ★ 作者要求：检测到候选的**那一帧**必须留证据
        from sr_od.app.div_uni.m7a_port import recorder as _rec

        _fr = _frame_grab()
        _rec.record("event_cands", _fr, n=len(boxes),
                    boxes=[[int(v) for v in b] for b in (boxes or [])[:6]])
    except Exception:                        # noqa: BLE001
        pass
    _add(boxes, cam)
    log.info("事件枚举：第 0 帧检出 %d 个候选", len(boxes))
    for probe in range(_EV_PROBE_MAX):
        if not boxes:
            break
        edge = any((b[0][0] + b[1][0]) / 2.0 < 0.10 * fw or (b[0][0] + b[1][0]) / 2.0 > 0.90 * fw
                   for b in boxes)
        if not edge:
            break
        _turn_ctx("event_area_find_next", "fine", _EV_PROBE_DEG / 120.0)
        time.sleep(0.35)
        cam += _EV_PROBE_DEG
        boxes = _interact_candidates_sorted(self)
        _add(boxes, cam)
        log.info("事件枚举：补帧 %d（+%.0f°）检出 %d 个候选", probe + 1, _EV_PROBE_DEG, len(boxes))
    # ★★ 2026-11-30（作者定）：**标题牌数量 = 应有事件数**，模型漏检必须被发现。
    _titles_n = len(_titles)
    if _titles_n > len(collected):
        log.warning("事件数量不一致：标题牌说 %d 个，模型只认出 %d 个 ⇒ FINE 补看",
                    _titles_n, len(collected))
        _decide("event_count_mismatch", titles=_titles_n, model=len(collected))
        for probe in range(_EV_PROBE_MAX):
            if len(collected) >= _titles_n:
                break
            _turn_ctx("event_area_find_next", "fine", _EV_PROBE_DEG / 120.0)
            time.sleep(0.35)
            cam += _EV_PROBE_DEG
            more = _interact_candidates_sorted(self)
            _add(more, cam)
            log.info("按标题牌补看 %d：再检出 %d 个 ⇒ 累计 %d/%d",
                     probe + 1, len(more), len(collected), _titles_n)
        if len(collected) < _titles_n:
            log.warning("补看后仍不足：有 %d 个事件没被模型检出（会被记为漏检）",
                        _titles_n - len(collected))

    # 转回正前方（按补了多少角度反向转回）
    if cam:
        _turn_ctx("event_area_find_next", "fine", -cam / 120.0)
        time.sleep(0.2)

    items = [b for (_brg, _h, b) in sorted(collected, key=lambda t: t[0])]
    log.info("事件枚举完成：去重后共 %d 个事件候选", len(items))
    _decide("event_enum", total=len(items))
    return items


def _back_to_area(max_seconds: float = _EV_DIALOG_SECONDS) -> bool:
    """判据：**回到区域**（作者口径：「点击选项和三角箭头到最后回到区域中就算互动完了」）。

    实现：阶段行能读到 + 画面不是全屏面板 ⇒ 认为已回到跑图状态。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    t0 = time.monotonic()
    while time.monotonic() - t0 < max_seconds:
        txt = _stage_text()
        try:
            # ★ 2026-12-14：原来是 `bool(auto.find_element(...)) if False else False`
            #   —— `if False` 把检测永久关掉（恒 False），vulture 报 unsatisfiable ternary。
            #   改成显式常量（**行为完全不变**），并记下为什么关：
            #   `auto` 通道在弹窗界面拿不到 UI 文本（实测「暂停面板」就是这样），
            #   开着它会把「有阶段行」误判成「面板挡着」⇒ 永远不返回 True。
            _panelish = False
        except Exception:                        # noqa: BLE001
            _panelish = False
        if txt and not _panelish:
            return True
        time.sleep(0.4)
    return False


def _interact_event(self, box, key0=None):
    """互动一个事件（作者 I11）：转过去 → 走近 → 按 F → 对话驱动 → 验"回到区域"。

    返回值：True（完成）/ False（放弃该候选）/ **"BEHIND"**（判定为事件背面 ⇒ 上层重置到正面）。

    选项策略：**随机选一项**（作者 2026-11-29 定：随机就好），日志记录选了第几个。
    对话上限：`_EV_DIALOG_STEPS` 步 / `_EV_DIALOG_SECONDS` 秒。
    """
    import random

    from sr_od.app.div_uni.m7a_compat import auto

    cx = (box[0][0] + box[1][0]) / 2.0
    log.info("互动事件：候选 cx=%.0f ⇒ FINE 居中", cx)
    try:
        # ★ 2026-11-29 21:5x（作者裁定 A）：事件互动**不追求精确居中**。
        #   实测 `_turn_to_door(max_steps=3)` 会调 9 轮 × 每轮最多 8 次 `_frame_door_box()`
        #   （整门模板一次 0.7s）⇒ 最坏 ~50 秒没有任何日志（r101/r102 就是这样卡住的）。
        #   现在：max_steps=1（3 轮）且**失败也继续** —— 事件本来就在正面，走近后按 F 才是关键。
        # ★★ 2026-11-30（作者要求：**函数复用，用形参输入**）：
        #   不再自己写第二个居中函数 —— 直接复用唯一的 `_rotate_feature_to_center`，
        #   通过 getter 形参把"目标从门换成事件候选"。
        def _ev_getter():
            """居中用的目标：**只用稳定检测**（外壳几何 + 掩码模板 + 整图模板）。

            ★ 2026-11-30（r123）：`_interact_candidates` 里混了 YOLO 的错框
              （实测把长椅/花丛框成事件），getter 在"事件"和"长椅"之间跳 ⇒ 居中 2 轮超时。
              外壳/模板是确定性的、每帧同一目标，才适合喂给闭环。
            """
            fr = _frame_grab()
            if fr is None:
                return None
            sc = float(fr.shape[1]) / 1920.0
            try:
                from sr_od.app.div_uni.m7a_port import event_templates as _ET

                stable = _ET.find_event_boxes(fr) or []
            except Exception:                # noqa: BLE001
                stable = []
            if not stable:
                return None
            b = min(stable, key=lambda bb: abs((bb[0][0] + bb[1][0]) / 2.0 - REF_CX))
            return ((b[0][0] * sc, b[0][1] * sc), (b[1][0] * sc, b[1][1] * sc))

        _fr0 = _frame_grab()
        _sc0 = (float(_fr0.shape[1]) / 1920.0) if _fr0 is not None else 1.0
        _box0 = ((box[0][0] * _sc0, box[0][1] * _sc0), (box[1][0] * _sc0, box[1][1] * _sc0))
        # ★ 2026-11-30 作者裁定 A：死区 0.05 太宽 —— r123 实测 6 次都是「偏差 -200px 也算已居中」，
        #   于是它**一次都没转**就朝偏 19° 的方向直走 18 秒 ⇒ 与事件擦肩而过。
        #   收紧到 0.015（4K 死区≈58px ≈ 1920 空间 29px ≈ 2.6°）。
        _TOL = 0.015
        _ok_center = _rotate_feature_to_center(_ev_getter, tol_ratio=_TOL, max_iters=6,
                                               iter_cap=6,
                                               label="事件居中", box0=_box0)
        # 放行前**再验一次**最终偏差（不许"函数说收敛了其实没对准"）
        if _ok_center:
            _chk = _interact_candidates_sorted(self) or []
            if _chk:
                _fr2 = _frame_grab()
                if _fr2 is not None:
                    _sc2 = float(_fr2.shape[1]) / 1920.0
                    _b = min(_chk, key=lambda bb: abs((bb[0][0] + bb[1][0]) / 2.0 - REF_CX))
                    _cx2 = ((_b[0][0] + _b[1][0]) / 2.0) * _sc2
                    _fw2 = float(_fr2.shape[1])
                    _err2 = abs(_cx2 - _fw2 * 0.5)
                    _dead = _TOL * _fr2.shape[1]
                    if _err2 > _dead * 1.5:
                        log.warning("事件居中复核不通过：残余偏差 %.0fpx > %.0fpx ⇒ 不放行",
                                    _err2, _dead * 1.5)
                        _decide("event_center_recheck", err=round(_err2), dead=round(_dead))
                        _ok_center = False
        log.info("互动事件[1]：FINE 居中（复用 _rotate_feature_to_center）→ %s",
                 "已居中" if _ok_center else "未收敛")

        # ★★ 居中失败就**不许走**（作者：居中不成功为什么允许走）
        if not _ok_center:
            log.warning("互动事件：居中失败 ⇒ 放弃走近（避免走错方向）")
            _decide("event_center_failed", cx=int((box[0][0] + box[1][0]) / 2))
            return "BEHIND"
    except Exception as exc:                     # noqa: BLE001
        # ★ 2026-11-30：居中**异常也不许走**（与"未收敛"同等对待）
        log.warning("互动事件[1]：居中异常 %s ⇒ 放弃走近（按未收敛处理）", type(exc).__name__)
        _decide("event_center_failed", why="exception", err=type(exc).__name__)
        return "BEHIND"

    # 走近（复用既有 approach_door 通道：F 提示为唯一闸门）
    try:
        log.info("互动事件[2]：开始走近（≤18s，按 W 并轮询 F）")
        _walk_res = _approach_door_until_f(18.0)
        log.info("互动事件[2]：走近结果 = %r", _walk_res)
        if _walk_res != "f_pressed":
            # 走近没出现 F ⇒ 再按一次 F 兜底（可能已贴身但提示区域没读到）
            log.info("互动事件[3]：走近没出现 F ⇒ 试按一次 F（会过白名单）")
            if not _press_f_series(key0):
                # 作者认定：这时候几乎都是"我们在事件的**背面**"（F 提示只在正面出现）
                log.info("互动事件[3]：按 F 未通过/未生效 ⇒ 判定为**事件背面**（交给上层重置）")
                return "BEHIND"
            log.info("互动事件[3]：按 F 已生效 ⇒ 进入对话")
    except Exception as exc:                     # noqa: BLE001
        log.warning("互动事件：走近异常 %s: %s", type(exc).__name__, exc)
        return False

    # 对话/选项驱动：随机点选项，或点 ▶▶▶ 箭头，直到**回到区域**
    t0 = time.monotonic()
    for step in range(_EV_DIALOG_STEPS):
        if _back_to_area(max_seconds=0.6):
            log.info("互动事件：已回到区域（第 %d 步）⇒ 完成", step)
            return True
        picked = False
        # ★ 2026-11-29：Automation 上没有 find_all_elements（属性面闸门抓到的），
        #   实际可用的多目标检索是 `search_text_in_ocr_results`（返回所有命中的文字块）。
        try:
            auto.take_screenshot()
            auto.perform_ocr()
            hits = auto.search_text_in_ocr_results("选项") or []
        except Exception:                        # noqa: BLE001
            hits = []
        if hits:
            idx = random.randrange(len(hits))    # 作者定：随机选一项
            try:
                auto.click_element(hits[idx])
                log.info("互动事件：第 %d 步点了选项 %d/%d", step, idx + 1, len(hits))
                picked = True
            except Exception as exc:             # noqa: BLE001
                log.debug("互动事件：点选项失败 %s", type(exc).__name__)
        if not picked:
            # 三角箭头 ▶▶▶：直接点画面右下偏中（对话推进区）
            _send_click_norm(0.72, 0.80)
            log.info("互动事件[4]：第 %d 步没找到选项 ⇒ 点▶▶▶推进 (0.72,0.80)", step)
        time.sleep(0.6)
        if time.monotonic() - t0 > _EV_DIALOG_SECONDS:
            break
    ok = _back_to_area(max_seconds=3.0)
    log.info("互动事件：%s（用时 %.1fs）", "完成" if ok else "超时未回到区域", time.monotonic() - t0)
    return ok


def _our_event_stage(self) -> None:  # noqa: D401
    """事件/铸造/异常区处理（替换 upstream 的 ``process_event_stage``）。

    ★ 2026-11-24 23:52 取证：走到事件框前时 F 提示确实出现（f.png 命中 0.944），
      走过头就消失（0.31）。upstream 的"面积增长 + 2 秒窗口"判定太慢 ⇒ 误判"可破坏物遮挡"。

    ★ 2026-11-25 12:00~12:35 三轮实机暴露：铸造区 ``detect_events()`` **完全看不到**
      「造物调试台」这个交互对象，于是每轮都是"看事件框→没有→转 45°→长距扫场"，
      12 分钟原地打转。但同一画面里 YOLO **能看到门候选**（596×815 的装饰门）。

    M3-A（2026-11-25 13:3x）：把"门候选"也用起来 ——
      ① 看到事件框 ⇒ 瞄准 + 边走边查 F（原有逻辑）；
      ② 没事件框但看到门候选 ⇒ **真的去接近它**（``_walk_into_door``，F 提示仍是唯一闸门）；
         接近失败 ⇒ 判定"多半是装饰门"，转开换方向，并进入 **30 秒冷却**，避免反复冲同一扇；
      ③ 都没有 ⇒ 转 45° 继续找；3 轮不成长距扫场。
    """
    key0 = _stage_key()

    def _door_sig(box):
        """门**签名**：原始 (中心x, 宽, 高)。

        ★ 2026-11-25 13:35：冷却按时间 ⇒ 反复冲同一扇装饰门；先改成 60px 分桶指纹。
        ★ 2026-11-25 18:12 实机又踩到：分桶**太细** —— 同一扇门宽度 599/604、高度 826/834
          会落在不同桶里（10 vs 9、13 vs 13），于是绕过冷却反复尝试。
          改成**原始数值 + 容差近邻匹配**（cx±150、宽±120、高±120 视为同一扇）。
        """
        (x1, y1), (x2, y2) = box
        return (int((x1 + x2) // 2), int(x2 - x1), int(y2 - y1))

    SIG_TOL = (150, 120, 120)      # cx / w / h 容差（px）
    DOOR_COOLDOWN = 300.0          # 同一扇 300 秒内不再试（装饰门不会变成可进的）
    ANY_COOLDOWN = 30.0            # 任意门 30 秒节流

    def _same_door(a, b) -> bool:
        return (abs(a[0] - b[0]) <= SIG_TOL[0]
                and abs(a[1] - b[1]) <= SIG_TOL[1]
                and abs(a[2] - b[2]) <= SIG_TOL[2])

    def _door_cooldown_ready(sig) -> bool:
        tries = getattr(self, "_door_bl_list", None)
        if tries is None:
            self._door_bl_list = []
            tries = self._door_bl_list
        now = time.monotonic()
        for old_sig, ts in tries:
            if _same_door(sig, old_sig) and (now - ts) <= DOOR_COOLDOWN:
                return False
        return (now - float(getattr(self, "_door_try_at", 0.0) or 0.0)) > ANY_COOLDOWN

    def _note_door_try(sig) -> None:
        self._door_try_at = time.monotonic()
        if getattr(self, "_door_bl_list", None) is None:
            self._door_bl_list = []
        self._door_bl_list.append((sig, time.monotonic()))

    # ★★★ 2026-11-29 21:4x（I11 规格，作者逐条定稿）：
    #   「有事件的区域 1/2/3 个都有，没法预设数量 ⇒ 重点是**完整识别出所有事件**」
    #   枚举：只扫正面（事件在前面排成一行），贴边才 FINE ±15° 补帧（≤2 次）→ 去重
    #   处理：从左到右，逐个互动（随机选选项，回到区域算完成）
    #   全部处理完 / 无可处理 ⇒ 交给 I7 过门链
    _ev_resets = 0
    _done = 0
    _evs: list = []
    while True:
        try:
            _evs = _enumerate_events(self)
        except Exception as exc:                 # noqa: BLE001
            log.warning("事件枚举异常 %s: %s", type(exc).__name__, exc)
            _evs = []
        _behind = False
        for _cand in _evs:
            try:
                if _ev_handled(_cand):
                    continue
                _lab = _prompt_label() or ""
                if _is_craft_device(_lab):
                    _mark_ev(_cand)
                    continue
                if "随意门" in _lab:
                    log.info("候选的 F 标签是「随意门」⇒ 判定为出口，直接按 F")
                    if _press_f_series(key0):
                        return
                    _mark_ev(_cand)
                    continue
                _st = _interact_event(self, _cand, key0)
                if _st is True:
                    _mark_ev(_cand)
                    _done += 1
                elif _st == "BEHIND":
                    # 事件背面：不绕行（作者裁定），交给外层重置到正面
                    _behind = True
                    _mark_ev(_cand)
                    break
                else:
                    _mark_ev(_cand)
                    _decide("event_interact", result="incomplete",
                            box=[list(_cand[0]), list(_cand[1])])
            except Exception as exc:             # noqa: BLE001
                log.warning("互动事件异常 %s: %s", type(exc).__name__, exc)
        if _behind and _ev_resets < _EV_RESET_MAX:
            _ev_resets += 1
            log.warning("事件判定为背面 ⇒ 重置位置到正面（第 %d/%d 次，作者裁定：不绕行）",
                        _ev_resets, _EV_RESET_MAX)
            _decide("event_reset", n=_ev_resets, reason="behind")
            try:
                _reset_position_closed(timeout=90.0)
            except Exception as exc:             # noqa: BLE001
                log.warning("事件背面重置异常 %s: %s", type(exc).__name__, exc)
            _clear_ev_marks("事件背面重置后")       # ★ 位置变了，旧"已处理"标记作废
            continue                                  # 重置后**重新枚举**
        break
    log.info("事件区：共枚举 %d 个候选，成功互动 %d 个 ⇒ 转找门", len(_evs), _done)
    _decide("event_area_done", enumerated=len(_evs), interacted=_done)

    # ★★ 事件区进门也一样：第一次先战术退出归位
    if _orientation_reload(self):
        key0 = _stage_key() or key0

    # ★★ 2026-11-29 21:2x（作者裁定 A）：事件区/奖励区**不再自己兜底**，
    #   统一交给 I7 规格的 _exit_door_strict：判门 → SEARCH 2 圈 → FINE 居中 →
    #   走近 → F → 面板链 → 验阶段；找不到就**重置位置（1 次）**，仍没有 ⇒ BLOCKED。
    #   作者口径：「它在这里找不到门的正面就应该直接去重置位置」
    #   实测依据（2026-11-29 21:1x）：奖励区那扇门是**背面**，眼睛法 score=0.000、
    #   整门模板 0.390（<0.65）⇒ 检测器本来就正确判"没有门"，是旧兜底在原地空转 90 秒。
    log.warning("事件区 3 轮未成 ⇒ 交给 I7 统一过门链（找不到门正面就重置，不再逐扇排除/盲走/扫场）")
    # ★★ 2026-11-30 作者裁定：**首次搜索只允许 FINE** —— 只有"交互完一个事件、还有剩余"
    #   才许 SEARCH；进区域第一次找门/找下一个事件时一步 9° 会把事件整步跳过。
    _allow_search = _done > 0
    log.info("过门链：allow_search=%s（本区域已成功互动 %d 个事件）", _allow_search, _done)
    _decide("event_area_exit", phase="enter_door", allow_search=_allow_search)
    try:
        _res = _exit_door_strict(allow_search=_allow_search)
    except Exception as exc:                     # noqa: BLE001
        log.warning("事件区：过门链异常 %s: %s", type(exc).__name__, exc)
        _res = "BLOCKED"
    log.info("事件区：过门链终态 = %s", _res)
    if _res == "EXIT_PASSED":
        return
    _decide("event_area_exit", result=_res)
    return

def _long_sweep(self, seconds_per_dir: float = 25.0, directions: int = 4) -> bool:
    """长距离扫场：每个方向**连续走 25 秒**（期间轮询 F），四方向覆盖大区域。

    ★ 2026-11-24 23:38：小步巡逻（每 5 秒转 90°）其实在原地打转，走不出几十米；
      而 DU 出口常在区域另一头，所以补一段"一口气走 25 秒"的长距扫场。
    """
    for i in range(directions):
        log.info("长距扫场 第 %d/%d 方向（连续走 %.0f 秒）", i + 1, directions, seconds_per_dir)
        if _walk_until_f_or_stage(self, max_seconds=seconds_per_dir):
            return True
        _turn_step("no_target_area", "search")
        time.sleep(0.3)
    return False


def _our_stage_finish(self) -> None:
    """区域收尾（替换 upstream 的 process_battle_stage_finish）。

    upstream 那版是"F 交互 → 点鼠标 → 横移 → 找门 → 重进"的长兜底链（单次找门 15 秒，
    外面还套 100×2 秒等待，实机 12:17 卡 4 分钟无输出），且用的是**有假阳性**的
    raw detect_random_door 与"屏幕绝对中心"坐标比较。我们这版只做三步：
      ① 有 F 交互提示就按 F；② 系统搜门；③ 不行就重进关卡。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    self.process_stage = False
    before = _stage_text()

    if auto.find_element(F_TEMPLATE, "image", 0.9, crop=F_CROP) is not None:
        log.info("收尾：检测到 F 交互提示 ⇒ 按 F")
        _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True)
        time.sleep(2.0)
        for _ in range(20):
            if self.check_click_close() or self.check_title():
                time.sleep(1.5)
            else:
                break

    if _ours_advance_after_battle(self, before):
        return
    if _screen_kind() == "settle_report":        # ★ 2026-12-22（run53）：同族守卫（结算页不重进关卡）
        log.info("收尾：结算报告页 ⇒ 停手，交回主循环收尾")
        return
    if self.stage_finish or self.end_loop:
        return

    log.info("收尾：搜门未推进 ⇒ 重进关卡")
    if self.process_re_enter():
        self.current_stage = ""


#: 区域类型的全部合法取值（= M7A 《get_text_type》里那张表）
AREA_TYPES = ("事件", "奖励", "遭遇", "异常", "铸造", "商店", "奇遇", "首领",
              "战斗", "精英", "转化", "财富", "休整", "空白", "位面")

#: **会出现随机事件的区域类型**（作者 2026-12-01 让我查过 wiki 后确认）：
#:   萌娘百科「区域-事件、区域-奖励、区域-遭遇 —— 事件、奖励、遭遇区域都会出现 1-2 个随机事件」
#:   BWIKI「差分宇宙中的事件区域都有两个事件，需要全部完成才能继续前进」
#:   其他区域（战斗/商店/财富/奇遇/铸造/休整/空白…）不该去找事件画框。
# 2026-12-02（作者裁定）：「异常」也算**有事件**的区域（和 事件/奖励/遭遇 同类），
# 否则它的画框一律被区域准入当 0 ⇒ 永不交互 ⇒ 整区跑废（实测 2/13 第一位面-异常）。
# 2026-12-18（作者，3/13 铸造实机）：**铸造区也有事件**（左侧蓝框事件画，截图
#   `debug/shots/zz_after_reset_0.png`；M7A 的 process_event_stage 本就含 铸造；`_our_event_stage` 的
#   说明也写着「事件/铸造/异常区」）⇒ 加进 `EVENT_AREA_TYPES`。
#   不加的后果：画框被第 10843 行「区域不是事件区 ⇒ 不当作事件」丢掉 ⇒ 无事件 ⇒ 闭眼门 + 无事件 ⇒ 重置
#   ⇒ 铸造区永远不交互 ⇒ 门永远闭眼（run38 18:50~19:16 死循环 26 分钟）。
EVENT_AREA_TYPES = ("事件", "奖励", "遭遇", "异常", "铸造")


def _is_known_area(station: str) -> bool:
    """区域名是否属于已知类型（含关键词即算，同 M7A 的 get_text_type）。"""
    return any(k in (station or "") for k in AREA_TYPES)


def _area_type_robust() -> str:
    """读区域类型；**读不准就转 20° 再读一次**，然后转回来。

    ★ 2026-11-28 16:4x 补的 M7A 行为（`diver.py: get_now_area` 的 deep=0 分支）：

        res = self.get_text_type(area_text, [...])
        if (res == '位面' or res is None) and deep == 0:
            self.mouse_move(20)      # 转一下再读
            读第二次
            self.mouse_move(-20)     # 转回去

    为什么有效：那行字是**3D 世界里的贴图**，视角偏一点可能被遮挡/模糊；
    转 20° 换一个视线角度再 OCR，成功率明显提高。转回去是为了不打乱朝向。
    """
    k = _stage_key()
    if k is not None and _is_known_area(k[3]):
        return k[3]

    log.info("区域类型读不准（阶段=%r）⇒ 转 20° 复读（M7A get_now_area deep=0）",
             None if k is None else k[3])
    _decide("area_reread", phase="turn", deg=20)
    _turn_step("area_probe", "probe")                 # 20°（TURN_PARAMS[probe]）
    time.sleep(0.35)
    k2 = _stage_key()
    _turn_step("area_probe", "probe", sign=-1.0)      # 转回原朝向
    time.sleep(0.2)
    if k2 is not None and _is_known_area(k2[3]):
        _decide("area_reread", phase="result", ok=True, area=k2[3])
        return k2[3]
    _decide("area_reread", phase="result", ok=False,
            area=None if k2 is None else k2[3])
    return k[3] if k is not None else ""


#: ⑦ 结构化回执（每轮闭环一行）
_receipt = _dbg.receipt

# ===================== ⑤b 升级到人（卡住时通知，而不是闷头重试）=====================
#: dsh-blocked-notify 的纯文本发信器（复用 打开自动化.py 的 DPAPI 凭据）
NOTIFY_MAIL_SCRIPT = r"D:\_TOOL_DSH\workbench\plugins\dsh-blocked-notify\send-text-mail.py"
#: 两次通知的最小间隔（防邮件风暴）
NOTIFY_MIN_INTERVAL = 600.0
_notify_last = 0.0


def _notify_human(subject: str, detail: str, *, force: bool = False) -> bool:
    """**升级到人**：卡住且自动恢复也无效时，发一封纯文本邮件并留现场标记。

    ★ 2026-11-28 17:4x（按 skill 清单 ⑤b 补）：作者大部分时间不在电脑前，
      原来卡住只会 `machine.escalate` 自动重置 + 写日志 —— 没人知道。
      这里做成"best effort，绝不抛出"：发不出去也要留下标记文件让别人能看到。

    行为：
      1. 写标记 ``debug/blocked/<时间>.json``（含原因/阶段/最近决策），**先保全现场**；
      2. 调用 ``send-text-mail.py`` 发纯文本邮件（10 分钟内不重复发，除非 force）；
      3. 记一条 decision（gate=notify_human），失败也只是 no-op。
    """
    global _notify_last

    import json as _json
    import subprocess
    import sys as _sys
    from pathlib import Path            # ★ 局部导入：runner 顶部没有全局 Path（实测 NameError）

    ok = False
    try:
        out_dir = Path("debug") / "blocked"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        marker = out_dir / f"{stamp}.json"
        try:
            _stage_now = _stage_text()
        except Exception:                    # noqa: BLE001
            _stage_now = ""                  # 读不到阶段行也不能拖垮"留现场标记"
        marker.write_text(_json.dumps({
            "time": stamp, "subject": subject, "detail": detail,
            "stage": _stage_now,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        if not force and (time.monotonic() - _notify_last) < NOTIFY_MIN_INTERVAL:
            log.info("通知冷却中（距上次 %.0fs < %.0fs）⇒ 只留标记 %s",
                     time.monotonic() - _notify_last, NOTIFY_MIN_INTERVAL, marker.name)
        elif not Path(NOTIFY_MAIL_SCRIPT).is_file():
            log.warning("通知脚本不存在：%s ⇒ 只留标记", NOTIFY_MAIL_SCRIPT)
        else:
            body = out_dir / f"{stamp}.txt"
            body.write_text(f"{detail}\n\n标记：{marker}\n", encoding="utf-8")
            proc = subprocess.run(
                [_sys.executable, NOTIFY_MAIL_SCRIPT,
                 "--subject", f"[差分宇宙] {subject}", "--body-file", str(body)],
                capture_output=True, text=True, timeout=90,
            )
            ok = "MAIL_OK" in (proc.stdout or "")
            log.info("通知人：%s（%s）", "已发送" if ok else "未发出",
                     (proc.stdout or proc.stderr or "").strip()[:80])
            if ok:
                _notify_last = time.monotonic()
    except Exception as exc:                 # noqa: BLE001
        log.warning("通知人失败（不影响主流程）：%s: %s", type(exc).__name__, exc)
    finally:
        try:
            _decide("notify_human", subject=subject, ok=ok, forced=force)
        except Exception as exc:                    # noqa: BLE001
            log.debug('_notify_human 忽略异常', exc)
    return ok


# ===================== 闭环重置位置（作者 2026-11-28 17:1x 要求）=====================
#: 各界面判据的裁剪区（都用**小裁剪 + 单行 OCR**，比全屏 OCR 快 3~5 倍）
RESET_CROP_STAGE = (0.00, 0.00, 0.30, 0.07)    # 阶段行「（4/13）第一位面-首领」
RESET_CROP_PAUSE = (0.58, 0.79, 0.30, 0.08)    # 暂停面板「暂离」（实测 @1349,895）
#: ★ 2026-11-29 22:4x（作者裁定 C）：差分宇宙的暂停面板是「週期演算」overlay，
#:   它的「暂离」实测在 y≈0.757（2646,1634 / 3840,2160），**落在上面那个裁剪区外** ⇒
#:   原来既判不出 pause、也点不到按钮。这里给一个覆盖两种面板的宽区。
RESET_CROP_PAUSE_WIDE = (0.55, 0.65, 0.42, 0.30)
RESET_CROP_RESUME = (0.20, 0.64, 0.34, 0.08)   # 模式选择「继续进度」（实测 @587,754）
RESET_CROP_START = (0.70, 0.86, 0.28, 0.10)    # 模式选择「开始游戏」（实测 @1587,960）
#: 轮询间隔：闭环靠"看到变化"推进，不靠 sleep
RESET_POLL = 0.18
#: 同一动作的最小重复间隔（防连点）
RESET_ACTION_GAP = 0.8


def _ocr_line(crop) -> str:
    """小裁剪单行 OCR（失败返回空串，**但会打出异常**）。

    ★ 2026-11-30（作者要求）：原来 `except Exception: return ""` 把病因全吞了 ——
      探测进程里三个裁剪都返回空串，`_screen_kind()` 因此恒为 unknown，
      却看不到任何异常信息。现在异常一律打 warning（带类型），空结果也 debug 一行。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
    except Exception as exc:                 # noqa: BLE001
        log.warning("_ocr_line 截图失败 %s: %s（crop=%r）", type(exc).__name__, exc, crop)
        return ""
    try:
        txt = (auto.get_single_line_text(crop=crop, max_retries=1) or "").strip()
    except Exception as exc:                 # noqa: BLE001
        log.warning("_ocr_line OCR 失败 %s: %s（crop=%r）", type(exc).__name__, exc, crop)
        return ""
    if not txt:
        log.debug("_ocr_line 空结果（crop=%r）", crop)
    return txt


def _ocr_frame_norm(bgr=None):
    """对**我们自己的帧**做 OCR，返回 ``[(text, rx, ry)]``（rx/ry 为 0~1 比例）。

    ★★ 2026-11-30 实测（决定性）：差分宇宙的暂停面板（週期演算 overlay）会**遮住**
      OneDragon 那条截图通道 —— `auto.screenshot` 拿到的是"角色立绘 + 世界背景"，
      **完全没有面板** ⇒ `perform_ocr()` 返回 0 条 ⇒ `_stage_text()` 为空 ⇒
      `_screen_kind()` 永远判不出 pause ⇒ 永远不点「暂离」，只会反复按 ESC。
      而我们自己的 4K 原生帧**能正常看到面板**。
      ⇒ 所以重置流程的判定全部改走这里：用 `auto._ocr.recognize(我们的帧)`。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    frame = bgr if bgr is not None else _frame_grab()
    if frame is None:
        return []
    # ★ P1：同一个帧对象（同一张图）第二次 OCR 直接返回上次结果（实测一次全屏 4.16s）
    _orig = frame
    if _OBS["active"] and _orig is _OBS["bgr"] and _OBS["rows"] is not None:
        return _OBS["rows"]
    try:
        import cv2

        h0, w0 = frame.shape[:2]
        if w0 != 1920:
            frame = cv2.resize(frame, (1920, int(round(h0 * 1920.0 / w0))),
                               interpolation=cv2.INTER_AREA)
        res = auto._ocr.recognize(frame) or []
    except Exception as exc:                 # noqa: BLE001
        log.warning("_ocr_frame_norm 失败 %s: %s", type(exc).__name__, exc)
        return []
    out = []
    h, w = frame.shape[:2]
    for box, (txt, sc) in res:
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
        except Exception:                    # noqa: BLE001
            continue
        out.append(((txt or "").strip(), ((min(xs) + max(xs)) / 2.0) / w,
                    ((min(ys) + max(ys)) / 2.0) / h))
    if _OBS["active"] and _orig is _OBS["bgr"]:
        _OBS["rows"] = out
    return out


#: `_stage_text_from_frame` 的按帧身份缓存（[frame, text]；P1 同款：`_obs_invalidate` 时清）
_STAGE_FRAME_CACHE: list = [None, ""]


def _stage_text_from_frame(bgr) -> str:
    """从**指定帧**读左上阶段行（裁剪 `screen.IN_RUN_LINE_CROP` 后 2× 放大再 OCR）。

    为什么需要（2026-12-14 实机）：`_screen_kind(bgr)` 传了帧时，旧代码**禁止**回落 auto 通道
    （那会去读实时屏幕，把离线用例判成实机）。但全屏 OCR（`_ocr_frame_norm`）对左上角
    那行小字**不可靠**：实测整帧只读到 6 行、阶段行整个丢失 ⇒ `_screen_kind` 判 unknown
    ⇒ 单步 fail-closed「不动作」，而 `_stage_text()`（走 auto 裁剪 OCR）却能读出来。
    这里对**传入的帧**做同一块裁剪 + 放大，既不离线读实时屏，也不丢阶段行。
    """
    if bgr is None:
        return ""
    # ★ 2026-12-16（作者：做 C）：**按帧对象身份缓存**（P1 同款）—— 同一帧上
    #   `_screen_kind_roi` / `_rec_kind` / `_stage_text` 都会读它，之前每次都重做 0.2~0.3s 的 crop OCR。
    _fc = _STAGE_FRAME_CACHE
    if _fc[0] is bgr:
        return _fc[1]
    try:
        import cv2

        from sr_od.app.div_uni.m7a_compat import auto, screen

        h, w = bgr.shape[:2]
        x, y, cw, ch = screen.IN_RUN_LINE_CROP
        crop = bgr[int(y * h):int((y + ch) * h), int(x * w):int((x + cw) * w)]
        if crop.size == 0:
            return ""
        crop = cv2.resize(crop, (crop.shape[1] * 2, crop.shape[0] * 2),
                          interpolation=cv2.INTER_CUBIC)
        res = auto._ocr.recognize(crop) or []       # noqa: SLF001
    except Exception as exc:                        # noqa: BLE001
        log.debug("_stage_text_from_frame 失败 %s: %s", type(exc).__name__, exc)
        return ""
    _out = " ".join((txt or "").strip() for _box, (txt, _sc) in res).strip()
    _fc[0] = bgr; _fc[1] = _out
    return _out


def _frame_region_has(crop, keywords, rows=None) -> bool:
    """在**我们自己的帧**的 OCR 结果里找关键词（crop 用 0~1 比例）。"""
    rows = rows if rows is not None else _ocr_frame_norm()
    x1, y1 = crop[0], crop[1]
    x2, y2 = x1 + crop[2], y1 + crop[3]
    for txt, rx, ry in rows:
        if not any(k in txt for k in keywords):
            continue
        if x1 <= rx <= x2 and y1 <= ry <= y2:
            return True
    return False


def _ocr_region_has(crop, keywords) -> bool:
    """区域里是否有任一关键词（走**全屏 OCR + 区域过滤**，不用单行裁剪）。

    ★ 2026-11-30 实测：`get_single_line_text(crop=大区域)` 在"区域里有好几行文字"时
      直接返回空串（暂停面板的宽区里同时有「暂离」「结束并结算」「第三位面(1/4)」），
      所以 `_screen_kind()` 永远判不出 pause。改成和 `_click_reset_button` 同源的
      "全屏 OCR + 中心点落在区域内 + 关键词包含"。
    """
    from sr_od.app.div_uni.m7a_compat import auto

    try:
        auto.take_screenshot()
        auto.perform_ocr()
    except Exception as exc:                 # noqa: BLE001
        log.warning("_ocr_region_has 取图/OCR 失败 %s: %s", type(exc).__name__, exc)
        return False
    x1, y1 = int(crop[0] * 1920), int(crop[1] * 1080)
    x2, y2 = x1 + int(crop[2] * 1920), y1 + int(crop[3] * 1080)
    for box, (txt, _sc) in (auto.ocr_result or []):
        t = txt or ""
        if not any(k in t for k in keywords):
            continue
        try:
            tl, br = auto.calculate_text_position(box, False)
        except Exception:                    # noqa: BLE001
            continue
        cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            return True
    return False


def _hud_kind(kind: str, action: str = "") -> None:
    """把"当前界面 + 准备做什么"刷到 HUD 上（不进截图）。"""
    try:
        from sr_od.app.div_uni.m7a_port import hud as _hud

        _hud.set(state=kind, action=action)
    except Exception:                        # noqa: BLE001
        pass


def _set_status_context(**kw) -> None:
    """把"阶段/标题牌/候选"等塞进状态页上下文（失败静默，绝不影响主流程）。"""
    try:
        from sr_od.app.div_uni.m7a_compat import dbg as _dbg

        _dbg.set_context(**kw)
    except Exception:                        # noqa: BLE001
        pass


#: 状态 -> **下一步要做什么**（中文，给状态卡/HUD 显示；唯一来源）
_NEXT_ACTION = {
    "in_run": "找事件/找门（W + FINE 微调）",
    "pause": "继续跑⇒ESC；重置⇒点「暂离」",
    "reward_panel": "点右上角 X 关闭奖励面板",
    "du_home": "点「继续进度」或「开始游戏」",
    "du_mode_select": "点「继续进度」",
    "du_confirm": "点「确认」（跨周提示）",
    "guide": "指南 → 星球图标 → 差分宇宙 → 前往参与",
    "phone_menu": "ESC 一次关掉手机菜单",
    "world_entrance": "按 F 进差分宇宙",
    "kicked": "被顶下线：点「确认」→ 登录页 → 点击进入 → 重置回局内",
    "supply_popup": "点「点击领取今日补给」领奖 → 继续进入流程",
    "station_select": "按优先级选站点卡（空白>商店>战斗>精英>奇遇>铸造>财富>奖励>事件>遭遇；首领/休整固定必选）→ 点确定",
    "choice_page": "选卡（黄标=图鉴未收集优先）→ 点「确认」",
    "item_desc": "点右上角 X 关闭道具说明框",
    "login": "点「点击进入」进游戏",
    "reward_popup": "点空白处关闭奖励弹窗",
    "event_story": "事件剧情文本页：点「▼」翻页/定位按钮推进",
    "event_options": "事件选项页：随机选一项→验证→确定",
    "unknown": "什么都不做，只等待（fail-closed）",
}


def _rec_kind(kind: str, bgr=None, rows=None) -> None:
    """录制一次界面判定（关闭录制时零成本），顺带更新状态页上下文。"""
    try:
        # ★ 2026-12-16（ROI 级联）：只用**该帧的阶段行裁剪 OCR**读阶段，别调 `_stage_text()`——
        #   它在非局内画面会回落全屏 OCR（~1.5~4s），ROI 省下的时间会被它吃掉。
        _frame_rk = bgr if bgr is not None else _frame_grab()
        _stage = (_norm_stage_text(_stage_text_from_frame(_frame_rk) or "")
                  if _frame_rk is not None else "")
        _set_status_context(kind=kind, 阶段=(_stage or "无"))
    except Exception:                        # noqa: BLE001
        pass
    try:
        from sr_od.app.div_uni.m7a_port import recorder as _rec

        frame = bgr if bgr is not None else _frame_grab()
        _rec.record(f"kind_{kind}", frame,
                    texts=[t for (t, _x, _y) in (rows or [])][:8])
        # ★ 状态卡三要素：状态 / 识别到什么 / 下一步
        from sr_od.app.div_uni.m7a_compat import dbg as _dbg

        _seed = f"状态={kind}"
        _txts = [t for (t, _x, _y) in (rows or [])][:4]
        if _txts:
            _seed += "  屏幕文字=" + "/".join(_txts)
        _dbg.set_view(kind=kind, seen=_seed,
                      next_action=_NEXT_ACTION.get(kind, "—"))
    except Exception:                        # noqa: BLE001
        pass


# ---------------------------------------------------------------- 大世界（G1，2026-12-15）
# 「两套界面判定共存」治理（docs/工程治理-屎山清理路线图.md G1）：
#   `_screen_kind()` 以前没有「大世界」⇒ 回到大世界后一律 `unknown` ⇒
#   `ensure_ready()` 的 unknown fail-closed 卡住（实机 23:47：恢复链已回到大世界却进不了）。
#   判据与 OneDragon `screen.current_screen() == "main"` **同源**：同一个模板
#   `assets/m7a/images/screen/main.png`、同一阈值 0.82（在 1920 宽帧上匹配）。
#   实测：大世界帧 debug/shots/agent_enter_2345.png → 0.990；tests/data 37 张 fixture 最高 <0.60。
_MAIN_SCREEN_T = 0.82
_MAIN_SCREEN_TPL: dict = {}


def _main_screen_score(frame) -> float:
    """`main.png` 模板在给定帧（缩到 1920 宽）上的最高分；读不到返回 0.0。"""
    if frame is None:
        return 0.0
    try:
        import cv2
        from pathlib import Path

        img = frame
        h0, w0 = img.shape[:2]
        if w0 != 1920:
            img = cv2.resize(img, (1920, int(round(h0 * 1920.0 / w0))),
                             interpolation=cv2.INTER_AREA)
        tpl = _MAIN_SCREEN_TPL.get("t")
        if tpl is None:
            pth = Path(__file__).resolve().parents[5] / "assets" / "m7a" / "images" / "screen" / "main.png"
            tpl = cv2.imread(str(pth), cv2.IMREAD_COLOR)
            if tpl is None:
                return 0.0
            _MAIN_SCREEN_TPL["t"] = tpl
        if tpl.shape[0] >= img.shape[0] or tpl.shape[1] >= img.shape[1]:
            return 0.0
        return float(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED).max())
    except Exception as exc:                          # noqa: BLE001
        log.debug("大世界模板匹配失败：%s", exc)
        return 0.0


# ---------------------------------------------------------------------------
# ★ 2026-12-16（作者：「每个区域的特征点所处的范围提取出来作为 ROI，大幅优化速度」）
#   **ROI 级联快判**：先对「特征文字固定所在的小裁剪」做裁剪 OCR（每块 ~0.1~0.5s），
#   命中即返回；**都不中才做全屏 OCR（~4.16s，P1 实测）走下面的完整判据链**（兜底不变）。
#   理论依据（调研见 docs/方案-动作后验-预期下一节点.md 旁的讨论）：
#     · 级联 / coarse-to-fine（Viola–Jones）：便宜的前级先筛，贵的后级只兜小部分
#     · foveation / active vision（arXiv 2609.04088）：只对 ROI 做高分辨率处理
#     · 两阶段解析（MinerU2.5 / PaddleOCR）：先粗定位、再对 box 原分辨率识别
#     · GUI 选择性感知（arXiv 2609.02309）：把算力花在 ROI 上
#   安全约定：
#     ① 顺序**与完整链一致**（pause → enemy_info → 阶段行 → du_confirm → reward_popup →
#        choice → station → du_home → guide），只覆盖「判据文字位置固定 + 帧/回归验过」的状态；
#     ② 其余状态（event_panel / login / kicked / supply_popup / item_desc / reward_panel /
#        phone_menu / du_mode_select / world_entrance / main / settle_report / mask / unknown）
#        一律退回全屏判据链 —— 行为不变，只是慢；
#     ③ 若 `_ocr_frame_norm` 被替换（单测/仿真注入 rows）→ **跳过 ROI**，保证注入用例语义不变。
ROI_PAUSE = RESET_CROP_PAUSE              # 右下：「暂离」(实测 0.70,0.83)


def _ocr_crop_rows(bgr, crop, *, upscale=1.0):
    """对**一帧的 crop**（0~1 比例）做裁剪 OCR → ``[(text, rx, ry)]``（rx/ry 是整帧比例）。

    与 ``_ocr_frame_norm`` 同一个 OCR 引擎；**不读实时屏**（离线用例只认传进来的帧）。
    """
    if bgr is None:
        return []
    try:
        import cv2

        from sr_od.app.div_uni.m7a_compat import auto

        h, w = bgr.shape[:2]
        x1, y1 = max(0, int(crop[0] * w)), max(0, int(crop[1] * h))
        x2, y2 = min(w, int((crop[0] + crop[2]) * w)), min(h, int((crop[1] + crop[3]) * h))
        sub = bgr[y1:y2, x1:x2]
        if sub.size == 0:
            return []
        if upscale and upscale != 1.0:
            sub = cv2.resize(sub, (int(sub.shape[1] * upscale), int(sub.shape[0] * upscale)),
                             interpolation=cv2.INTER_CUBIC)
        res = auto._ocr.recognize(sub) or []       # noqa: SLF001
    except Exception as exc:                       # noqa: BLE001
        log.debug("_ocr_crop_rows 失败 %s: %s", type(exc).__name__, exc)
        return []
    out = []
    for box, (txt, _sc) in res:
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
        except Exception:                          # noqa: BLE001
            continue
        out.append(((txt or "").strip(), (x1 + (min(xs) + max(xs)) / 2.0) / w,
                    (y1 + (min(ys) + max(ys)) / 2.0) / h))
    return out


def _screen_kind_roi(bgr=None):
    """ROI 快判（2026-12-16）：只做**最热、最便宜**的两个 —— 暂停面板 / 局内阶段行。

    ★ 为什么只两个（实测，2026-12-16 16:57~16:59）：
      · 4K 实机帧全屏 OCR ~1.8~2.0s（P1 记的 4.16s 是峰值帧）；裁一块小区域 OCR 0.2~0.3s；
      · **级联很多块会把非快判界面的成本叠起来**：event_panel 2.8s → 4.9s、item_desc 1.4s → 3.8s
        （它们每个都要先把 6~7 块 crop 跑完再回落全屏）⇒ 不能全局铺开；
      ⇒ 只保留命中率最高、判断最便宜的：① pause（右下「暂离」，0.2s；原先全屏 2s）
         ② in_run / adventure_exit（左上阶段行裁剪，0.27s）。其余状态**照旧全屏链**（行为不变、不倒退）。
    """
    frame = bgr if bgr is not None else _frame_grab()
    if frame is None:
        return None, None

    # ① pause（完整链第 1 位）：crop 里「暂离」（2026-12-16：大厅的「结束并结算」不算）
    rows = _ocr_crop_rows(frame, ROI_PAUSE)
    if _frame_region_has(ROI_PAUSE, _UK.PAUSE_LEAVE, rows=rows):
        return "pause", rows

    # ② 阶段行（完整链第 3 位）：in_run / adventure_exit（crop 内部 2× 放大，和 _stage_text_from_frame 同源）
    try:
        stage = _stage_text_from_frame(frame)
    except Exception:                              # noqa: BLE001
        stage = ""
    if stage and "/" in stage and any(ch.isdigit() for ch in stage):
        try:
            if _unsupported_area_exit_needed(rows=[], frame=frame, stage_text=stage):
                return "adventure_exit", []
        except Exception:                          # noqa: BLE001
            pass
        return "in_run", []
    return None, None

#: ★ ROI 快判只在 `_ocr_frame_norm` 没被替换时启用（单测/仿真注入 rows 时跳过）
_OCR_FRAME_NORM_ORIG = _ocr_frame_norm


def _screen_kind(bgr=None) -> str:
    """判定当前界面：``in_run`` / ``pause`` / ``du_home`` / ``terminal`` / ``unknown``。

    ★ 2026-12-16：先走 **ROI 级联快判**（`_screen_kind_roi`，小裁剪 OCR）；没命中才做
      全屏 OCR 走下面的完整判据链（兜底，判据不变）。
    """
    if _ocr_frame_norm is _OCR_FRAME_NORM_ORIG:
        try:
            _roi_kind, _roi_rows = _screen_kind_roi(bgr)
        except Exception as _e_roi:                # noqa: BLE001
            log.debug("_screen_kind ROI 快判失败（走全屏兜底）：%s", _e_roi)
            _roi_kind, _roi_rows = None, None
        if _roi_kind is not None:
            _rec_kind(_roi_kind, bgr, _roi_rows)
            return _roi_kind
    # ★★ 2026-11-29 22:4x（作者裁定 C）：**暂停面板必须先判**。
    #   差分宇宙的「週期演算」overlay 是半透明遮罩，**左上阶段行依然可见** ——
    #   原来先判阶段行 ⇒ 永远返回 in_run ⇒ 永远不去点「暂离」，只会反复按 ESC。
    _rows = _ocr_frame_norm(bgr)            # ★ 用我们自己的帧（OneDragon 通道看不到面板）
    # ★ 2026-12-16（实机 14:36 撞出来的）：**暂停面板只认「暂离」**。
    #   原来判据是 `PAUSE_LEAVE + SETTLE_FORBIDDEN`（「暂离」**或**「结束并结算」）——
    #   可「结束并结算」在差分宇宙大厅的周期演算卡上也有（探索进度 9/13 那页，
    #   旁边就是「继续进度」）⇒ 大厅被误判成 pause ⇒ flow 去点「暂离」点空 / 卡住。
    #   真正的暂停面板固定有「暂离」（RESET_CROP_PAUSE 实测 @1349,895）——只认它。
    if _frame_region_has(RESET_CROP_PAUSE_WIDE, _UK.PAUSE_LEAVE, rows=_rows):
        _rec_kind("pause", bgr, _rows)
        return "pause"
    # ★ 2026-12-14：**「敌方信息」面板**必须先判 —— 它遮住左上阶段行，
    #   旧代码于是把阶段行读成空 ⇒ 判 unknown（单步 fail-closed）或误判 in_run。
    #   判据/关闭都复用已有实现（`_enemy_info_open` / `_close_enemy_info`），不新造。
    # ★ 2026-12-15（20:39 预提交事故）：**传了 bgr 就只认这一帧的 OCR**。
    #   原来这里无条件调 `_enemy_info_open()`（它内部 auto.take_screenshot + 读实时屏）⇒
    #   实机正在「敌方信息」面板时，**9 个离线 fixture 用例 + 20261201 回放基线**全被判成
    #   enemy_info（"离线判定必须只看传进来的那一帧" 的老规矩被这条实屏判据破坏了）。
    #   现在：有帧 ⇒ 用该帧 OCR 行里找；没帧（实机）⇒ 照旧用 `_enemy_info_open()`。
    # ★ 2026-12-17（实机 22:14 / 23:55 怪坐标根因）：**不再在 _screen_kind 里调 `_enemy_info_open()`**
    #   （它内部 `auto.take_screenshot()` 会把共享 auto 的 screenshot_pos 重置成 (0,0)，
    #   与入口线程的 `auto.find_element(crop)` 竞态 ⇒ 偏移丢失 ⇒ 点到裁剪内相对坐标）。
    #   一律用**我们自己的帧**的 OCR 行（`_rows`，bgr=None 时也是 `_frame_grab()` 的帧）判顶部 30%。
    try:
        _ei_txt = "".join(t for (t, _x, _y) in _rows if (_y or 0.0) <= 0.30)
        if ("敌方信息" in _ei_txt) or ("敌人信息" in _ei_txt):
            _rec_kind("enemy_info", bgr, _rows)
            return "enemy_info"
    except Exception as _e_ei:                  # noqa: BLE001
        log.debug("敌方信息面板判定失败（忽略）：%s", _e_ei)



    _stage_hit = _frame_region_has(RESET_CROP_STAGE, ("/",), rows=_rows)
    # ★ 离线判定（传了 bgr）时**不许**回落 auto 通道 —— 那会去读当前实机屏幕，
    #   把离线用例判成实机状态（2026-11-30 实测：du_home 用例被判 in_run）
    # ★ 2026-12-14：传了帧时也要读阶段行（用**该帧**的裁剪 OCR，不去读实时屏）——
    #   否则全屏 OCR 丢那行小字 ⇒ 判 unknown ⇒ 单步 fail-closed。
    if _stage_hit:
        stage = ""
    elif bgr is not None:
        # ★ 2026-12-14：**传了帧就绝不许回落实机 OCR** —— 这是我早上加 `_stage_text_from_frame`
        #   时留下的尾巴：`or _ocr_line(...)` 会在离线帧读不到阶段行时去读**当前实屏**，
        #   于是 11 个离线 fixture 全被判成 in_run（实屏正好在 2/13 局内）。
        #   离线判定必须只看传进来的那一帧（调用方保证形状/契约）。
        stage = _stage_text_from_frame(bgr)
    else:
        stage = _ocr_line(RESET_CROP_STAGE)
    if _stage_hit or ("/" in stage and any(ch.isdigit() for ch in stage)):
        # ★ 2026-12-14（v2 状态机）：**未支持区域（冒险）⇒ 退出并结算**。
        #   判据 `_unsupported_area_exit_needed()`（精确+冲突词+双源+来源一致），排在 in_run 之前。
        #   实测阶段行 OCR 抖动（全屏丢行/掉数字），所以把 crop 读到的 stage 也传进去当第二源。
        try:
            _gate_stage = stage or (
                _stage_text_from_frame(bgr) if bgr is not None else _ocr_line(RESET_CROP_STAGE))
            if _unsupported_area_exit_needed(rows=_rows, frame=bgr, stage_text=_gate_stage):
                _rec_kind("adventure_exit", bgr, _rows)
                return "adventure_exit"
        except Exception as _e_ua:              # noqa: BLE001
            log.debug("未支持区域判定失败（忽略）：%s", _e_ua)
        _rec_kind("in_run", bgr, _rows)
        return "in_run"
    if bgr is None and "暂离" in _ocr_line(RESET_CROP_PAUSE):
        return "pause"
    # ★★ 2026-11-30（离线仿真发现）：**确认弹窗必须判在 du_home 之前**。
    #   弹窗正文「…确定继续进度吗？」里含有「继续进度」四个字，而下面 du_home 的关键词
    #   判定一旦用子串就会先命中它 ⇒ 永远判 du_home ⇒ 跑去点「继续进度/开始游戏」按钮
    #   （弹窗里根本没有）⇒ 作者看到的"怎么又不点确认了"。
    _JOIN = "".join(t for (t, _rx, _ry) in _rows)
    # ★ 2026-12-31（作者同意）：**差分宇宙·人才管理阶段（招聘阶段）** —— 雪鸮面具等「人才管理」效果
    #   过门选完下一站点「确定」后插入的中间页：横幅「招聘阶段，请选择一个区域」+ 三张区域卡 + 底部「确认」。
    #   旧状态机不认识它 ⇒ unknown fail-closed（实机 09:29~10:09 空转 40 分钟、274 步）。
    if ("人才管理阶段" in _JOIN) or ("招聘阶段" in _JOIN):
        _rec_kind("talent_recruit", bgr, _rows)
        return "talent_recruit"
    # ★ 2026-12-22（run52 实机 ×2）：选择页的「拥有祝福 / 拥有方程」详情浮层（点「查看祝福与方程」展开）。
    #   展开后**标题被盖住** ⇒ 原判据判 unknown ⇒ fail-closed 卡 90s 超时 → 强制重置（每次 ~165s）。
    #   区分：正常选择页是「查看祝福与方程」+ 标题（选择祝福/…）；展开态是「拥有祝福 / 拥有方程」
    #   +「查看方程详情 / 收起」。动作：点「收起」（`_close_choice_detail`，flow 的 choice_detail 分支）。
    if (("拥有祝福" in _JOIN) or ("拥有方程" in _JOIN)) and (
            ("查看方程详情" in _JOIN) or ("收起" in _JOIN)):
        _rec_kind("choice_detail", bgr, _rows)
        return "choice_detail"

    if "确定继续进度" in _JOIN or ("确认" in _JOIN and "取消" in _JOIN and "提示" in _JOIN):
        _rec_kind("du_confirm", bgr, _rows)
        return "du_confirm"

    # ★ 2026-11-30（作者裁定 B + 修正）：**登录/进入游戏界面**
    # ★ 2026-11-30 实机（事件闭环最后一段）：**获得物品弹窗**
    #   判据：「获得物品」+「点击空白处关闭」。它没有差分宇宙标题、也没阶段行，必须单独判。
    # ★ 2026-12-01（作者裁定 A）：**奖励类弹窗判据放宽**。
    #   实测过门后会弹「财猫面具 / 面具已升级 / 获得愿力 +145 / 点击空白处关闭」——
    #   它没有「获得物品」四个字，旧判据认不出 ⇒ 落到 unknown 卡住。
    #   共同特征：底部都有「点击空白处关闭」⇒ 单凭它即可认定为"点击关闭类弹窗"。
    if ("获得物品" in _JOIN or "点击空白处关闭" in _JOIN) and (
            "点击空白处关闭" in _JOIN or "点击空白" in _JOIN):
        _rec_kind("reward_popup", bgr, _rows)
        return "reward_popup"

    # ★ 2026-12-01（作者裁定 A）：**列车补给弹窗**（每次进游戏弹一次）。
    #   实测文案：「列车补给 / 剩余：9 天 / 点击领取今日补给 / UID:…」
    #   它没有差分宇宙标题、没有阶段行，判在 login 之前（login 页不含「列车补给」）。
    if "列车补给" in _JOIN and ("点击领取" in _JOIN or "补给" in _JOIN):
        _rec_kind("supply_popup", bgr, _rows)
        return "supply_popup"

    # ★ 2026-12-15（作者）：**欢愉假面 · 选择一张面具**（开局/新一局开头的面具页）。
    #   必须在 in_run/choice 之前 —— 左上「差分宇宙」会被 stage/标题判据吃掉。
    try:
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_mk
        if any(k in _JOIN for k in _UF_mk.MASK_KEYS):
            _rec_kind("mask", bgr, _rows)
            return "mask"
    except Exception as _e_mk:                  # noqa: BLE001
        log.debug("面具页判定失败（忽略）：%s", _e_mk)

    # ★ 2026-12-01（作者裁定 A）：**选择页**（奇物/祝福/方程/奇迹 三选一）。
    #   实机措辞：「选择你的奇迹」「愿力满盈」（见 choice.CHOICE_TITLES）。
    #   动作交给既有 `_handle_choice_page()`（内部用 choice.pick_card 的"黄标=图鉴未收集优先"）。
    try:
        from sr_od.app.div_uni.m7a_port import choice as _choice_mod
        if any(k in _JOIN for k in _choice_mod.CHOICE_TITLES):
            _rec_kind("choice_page", bgr, _rows)
            return "choice_page"
    except Exception:                        # noqa: BLE001
        pass

    # ★ 2026-12-01（作者裁定 A）：**道具说明框**（点错时会弹出来）。
    #   实测文案：「星琼 / 如同流星般划过夜空… / 稀有货币 / 当前持有：690」
    #   判据：有「稀有货币」+「当前持有」⇒ 说明框；动作是点右上角 X 关掉。
    if ("稀有货币" in _JOIN or "当前持有" in _JOIN) and ("星琼" in _JOIN or "材料" in _JOIN or "消耗品" in _JOIN):
        _rec_kind("item_desc", bgr, _rows)
        return "item_desc"

    # ★ 2026-12-01（作者定稿）：**选择下一站（站点卡）**
    #   实测文案：「差分宇宙 / 选择下一站 / 选择一张站点卡 / 重抽 / 确定」
    # ★ 2026-12-13：改用 ui_keys（唯一来源）—— 原来只认「选择一张站点卡」，
    #   「选择站点卡」/4.1 区域改造页会被判 unknown ⇒ 单步 fail-closed 卡死。
    if (_UK.any_in(_JOIN, _UK.STATION_NEXT) or _UK.any_in(_JOIN, _UK.STATION)) and (
            "站点卡" in _JOIN or "确定" in _JOIN):
        _rec_kind("station_select", bgr, _rows)
        return "station_select"

    #   作者要求：**不能只认「点击进入」**，要认整个界面（多锚点 + 几何）。
    #   判据（至少命中两条）：
    #     ① 右侧竖排图标区（x 0.90~1.00, y 0.02~0.45）≥2 个：公告/更新/设置/登出/退出
    #     ② 底部中间（x 0.30~0.70, y 0.88~1.00）有「点击进入」
    #     ③ 左下角有版本号 CNPROD…
    def _in_box(rx: float, ry: float, box) -> bool:
        bx, by, bw, bh = box
        return bx <= rx <= bx + bw and by <= ry <= by + bh

    # ★ 2026-12-01（作者裁定 A）：**被顶下线弹窗**（两台设备同登时出现）。
    #   实测文案：「提示 / 账号已经在其它设备登录，此设备账号被强制下线 / 确认」
    #   判在 login 之前：这个弹窗没有「点击进入」，而 login 页不含这句长文案，不会互相误判。
    if ("账号已经在其它设备登录" in _JOIN or "被强制下线" in _JOIN) and "确认" in _JOIN:
        _rec_kind("kicked", bgr, _rows)
        return "kicked"

    _RIGHT = (0.90, 0.02, 0.10, 0.43)
    _BOTTOM = (0.30, 0.88, 0.40, 0.12)
    _VER = (0.00, 0.93, 0.30, 0.07)
    _right_hits = sum(
        1 for (t, _rx, _ry) in _rows
        if _in_box(_rx, _ry, _RIGHT) and any(k in t for k in ("公告", "更新", "设置", "登出", "退出"))
    )
    _bottom_hit = any(
        "点击进入" in t for (t, _rx, _ry) in _rows if _in_box(_rx, _ry, _BOTTOM)
    )
    _ver_hit = any(
        ("CNPROD" in t.upper() or "PROD" in t.upper())
        for (t, _rx, _ry) in _rows if _in_box(_rx, _ry, _VER)
    )
    # ★ 2026-12-01：登录页有「开始游戏 / 星穹列车」两个按钮，其中 **「星穹列车」只在登录页出现**
    #   （差分宇宙主界面没有）。用它当强信号，压住 du_home 的「开始游戏」误命中。
    # ★ 2026-12-16（实机 22:47）：**「星穹列车」必须是精确文本、且在下半屏** ——
    #   任务/货币战争页里有一行「星穹列车-派对车厢」（任意子串命中 ⇒ +2 ⇒ 误判 login，
    #   探针 23:29 因此白耗 ~50 秒「点『点击进入』15 秒超时」×3 + ESC 3 次）。
    #   真登录页：精确「星穹列车」在 (0.499, 0.842)；且它不靠这条也够 2 分（右侧图标 4 + 版本号）。
    _train_hit = any(
        (t or "").strip() == "星穹列车" and (_ry or 0.0) >= 0.75
        for (t, _rx, _ry) in _rows
    )
    _login_score = int(_right_hits >= 2) + int(_bottom_hit) + int(_ver_hit)
    if _train_hit:
        _login_score += 2
    if _login_score >= 2:
        log.info("界面=login（右侧图标 %d 个 / 点击进入=%s / 版本号=%s）",
                 _right_hits, _bottom_hit, _ver_hit)
        _rec_kind("login", bgr, _rows)
        return "login"

    # ★★ 2026-12-30（作者：已知界面补进状态机）：**差分宇宙「周期演算 / 常规演算」详情页**。
    #   实测 19:08：上次把游戏停在这页 ⇒ ensure_ready `_screen_kind()`=unknown ⇒ 15s fail-closed。
    #   特征：右下「启动「差分宇宙」」/「进入星阶模式」按钮 +「本周首领敌人」「通过可获得积分」。
    if ("启动「差分宇宙」" in _JOIN) or ("进入星阶模式" in _JOIN) or (
            "通过可获得积分" in _JOIN and "本周首领敌人" in _JOIN):
        _rec_kind("du_detail", bgr, _rows)
        return "du_detail"

    # ★ 2026-12-17（run25 19:51 实机，作者：确认是状态机问题就改状态机）：**判据归属**——
    #   模式选择页（标题「模式选择」+ 常规演算/周期演算）**也有「继续进度 / 结束并结算」**，
    #   旧顺序 du_home 的判据（_has_resume）在前 ⇒ 被抢走（真机帧 0435_195114 / now_1857 验证），
    #   `ui_flow.classify` 与 docs/状态机.md 都写的是「模式选择」优先（判据比大厅具体）⇒ 对齐状态表。
    #   `du_mode_select` = 差分宇宙「模式选择」页（常规演算 / 周期演算 / 继续进度）
    if ("模式选择" in _JOIN) or ("常规演算" in _JOIN and "周期演算" in _JOIN):
        _rec_kind("du_mode_select", bgr, _rows)
        return "du_mode_select"


    # ★ 2026-11-30：差分宇宙主界面/模式选择页 —— 关键词改成**精确等于按钮文字**，
    #   不用子串（否则任何正文里带「继续进度」都会误判）。
    # ★ 2026-12-01：**收紧**。「开始游戏」在登录页也有 ⇒ 单独出现不算 du_home；
    #   必须有「继续进度 / 结束并结算」，或「开始游戏 + 模式选择/常规演算/周期演算」才算。
    _menu_texts = {t.strip() for (t, _rx, _ry) in _rows}
    _has_resume = bool(_menu_texts & {"继续进度", "结束并结算"})
    _has_start = "开始游戏" in _menu_texts
    # ★ 2026-12-24（指南详情页被误判成 du_home）：「乐园漫记」也出现在**指南→旷宇纷争**页的卡片名里
    #   （货币战争 / 乐园漫记 / 智械帝皇…，实测 (0.818,0.374)）⇒ 只看文本会把它判成大厅 ⇒ 大厅动作
    #   （点徽章 (0.095,0.924) / 继续进度 / 开始游戏）全落到指南页上（claim 等 6s 后 BLOCKED_WEEKLY_NO_PANEL）。
    #   现在：① 文本里有「星际和平指南」⇒ 指南页，不算大厅；②「乐园漫记」必须在左上标题区
    #   （rx≤0.30, ry≤0.25；大厅实测 (0.108,0.112)）。
    _is_guide_text = "星际和平指南" in _JOIN
    _has_home_title = (
        (not _is_guide_text)
        and any(t.strip() == "乐园漫记" and rx <= 0.30 and ry <= 0.25 for (t, rx, ry) in _rows)
    )
    # 登录页特征（星穹列车/点击进入）—— 有它们就说明「开始游戏」是登录按钮，不能算 du_home
    _login_like = _train_hit or _bottom_hit
    if _has_resume or _has_home_title or (_has_start and not _login_like and not _is_guide_text):
        _rec_kind("du_home", bgr, _rows)
        return "du_home"
    # ★★ 2026-11-30：**世界里的差分宇宙入口**（F 提示「差分宇宙」）。
    #   重置把角色踢出局后就会停在这里；原来没有这个状态 ⇒ 判 unknown ⇒ 又开始瞎按 ESC。
    #   用我们自己的帧 OCR 判断（OneDragon 通道在这个场景也不可靠）。
    # ★★ 2026-11-30：**手机菜单**（角色/商店/好友/委托…）。在世界里按 ESC 会打开它；
    #   原来把它判成 unknown，然后 unknown 分支又按 ESC ⇒ 开/关死循环。
    # ★★ 2026-11-30（作者裁定 A）：把**入口链**也纳入状态机。
    #   `guide` = 星际和平指南页（默认停在「每日实训」标签，有「星际和平指南」标题）
    if "星际和平指南" in _JOIN:
        _rec_kind("guide", bgr, _rows)
        return "guide"
    # ★ 2026-11-30：**积分奖励面板**（周期演算的奖励一览，右上角有 X）。实测它曾被判成
    #   world_entrance（背后世界的 F 提示被读到）⇒ 重置流程卡在它上面。
    if ("积分奖励" in _JOIN and "规则说明" in _JOIN):
        _rec_kind("reward_panel", bgr, _rows)
        return "reward_panel"

    _PHONE_KW = ("商店", "好友", "委托", "背包", "成就", "指南", "旅途事记")
    _phone_hits = sum(1 for (t, _rx, _ry) in _rows if any(k in t for k in _PHONE_KW))
    if _phone_hits >= 2:
        _rec_kind("phone_menu", bgr, _rows)
        return "phone_menu"
    # ★ 2026-11-30（实机抓文本）：**差分宇宙的事件界面**
    #   判据（三条同时成立，都来自实机 OCR）：
    #     ① 左上角有「差分宇宙」小标题（rx≈0.07, ry≈0.05）
    #     ② 左上角有「事件」（rx≈0.07, ry≈0.07）
    #     ③ 右侧（rx≥0.60）有「模拟宇宙」或较长正文（ry≈0.51~0.62）
    _tl = [(rx, ry) for (t, rx, ry) in _rows if t.strip() in ("差分宇宙", "事件")]
    _tl_top = any(ry <= 0.15 for (_rx, ry) in _tl)
    _right_panel = any(rx >= 0.60 and ry >= 0.45 and len(t) >= 4 for (t, rx, ry) in _rows) \
        or any(t.strip() == "模拟宇宙" and rx >= 0.60 for (t, rx, ry) in _rows)
    if _tl_top and _right_panel and any(t.strip() == "事件" for (t, _x, _y) in _rows):
        # ★ 2026-12-31（作者裁定 A，事件页拆状态）：旧 `event_panel` 把剧情文本页和选项页混成一个状态
        #   ⇒ `_event_options_right()`（右正文里以「。」结尾的短句+紧跟一行）把剧情正文当选项
        #   （16:13 事件「冒牌眷属」'相对。' 等）⇒ 连点 10 次 BLOCKED_EVENT_OPTION_UNCONFIRMABLE（~100s）。
        #   按画面判：event_options = 有 ❇ 选项 或 有「确定/确认」按钮（rx≥0.72，0.45≤ry≤0.92）；
        #   event_story = 纯剧情文本页（只有 ▼ 翻页）。
        _ev_opt = any("❇" in (t or "") for (t, _rx, _ry) in _rows)
        _ev_cbo = any(("确定" in (t or "") or "确认" in (t or "")) and rx >= 0.72 and 0.45 <= ry <= 0.92
                      for (t, rx, ry) in _rows)
        if _ev_opt or _ev_cbo:
            _rec_kind("event_options", bgr, _rows)
            return "event_options"
        _rec_kind("event_story", bgr, _rows)
        return "event_story"

    # ★ 2026-12-14（作者：「那个面板也加入状态机呗」）：**「敌方信息」面板**。
    #   实测（tests/data/enemy_info_panel.png）：OCR「敌方信息 / 详情 / 技能 / 第1波」。
    #   它遮住左上阶段行 ⇒ 必须判在 in_run 之前，否则会被当成「进战/无阶段行」。
    if "敌方信息" in _JOIN or "敌人信息" in _JOIN:
        _rec_kind("enemy_info", bgr, _rows)
        return "enemy_info"

    # ★ 2026-12-14（作者裁决 A）：**结算报告页**必须先判 —— 这一页也有「差分宇宙」，
    #   原来被判成 world_entrance ⇒ 单步"暂不处理"，卡在结算页。
    #   13/13 打完后进门即自动结算（不需要暂停面板那套）⇒ 正解是点「返回主界面」。
    if ("分析报告" in _JOIN or "探索成功" in _JOIN) and ("返回主界面" in _JOIN or "探索队伍" in _JOIN):
        _rec_kind("settle_report", bgr, _rows)
        return "settle_report"
    if _frame_region_has((0.0, 0.30, 1.0, 0.70), ("差分宇宙",), rows=_rows):
        return "world_entrance"
    # 终端前的 F 提示（世界内）
    # ★ 2026-12-17（实机停在「差分宇宙入口」时 test_screen_unification 假失败）：
    #   `_f_prompt()` 读的是**实时屏**（FindWindow/F 提示）——传了帧（离线判定）时不许再问实时屏。
    try:
        if bgr is None and _f_prompt() and "差分宇宙" in (_prompt_label() or ""):
            return "world_entrance"
    except Exception as exc:                        # noqa: BLE001
        log.debug('_screen_kind 忽略异常', exc)
    # ★ 2026-12-15（工程治理 G1）：「大世界」状态 `main`（以前这里直接 `unknown`）。
    try:
        _ms_frame = bgr if bgr is not None else _frame_grab()
        if _main_screen_score(_ms_frame) >= _MAIN_SCREEN_T:
            _rec_kind("main", bgr, _rows)
            return "main"
    except Exception as exc:                          # noqa: BLE001
        log.debug("_screen_kind 大世界判定异常：%s", exc)
    return "unknown"
#: 暂停面板「暂离」白条区域（x, y, w, h）—— 判**面板已完全显示**（淡入动画结束）用
PAUSE_BAR_ROI = (0.62, 0.795, 0.32, 0.055)


def _pause_panel_ready(frame=None) -> bool:
    """暂停面板是否已**完全显示**（按钮可点）。

    ★ 2026-12-18（run30 的 leave_target 帧）：点「暂离」时面板还在淡入（按钮发灰、背景透出来）
      ⇒ 点击无效（被当成关面板）⇒ 重置里「重开面板再点」多少次都点空。
      该 ROI 实测：淡入中 均值 120~139 / 白像素占比 0.0；完全显示 均值 203~205 / 白占比 0.73。
    """
    import cv2

    f = frame if frame is not None else _frame_grab()
    if f is None:
        return False
    h, w = f.shape[:2]
    x, y, rw, rh = PAUSE_BAR_ROI
    sub = f[int(y * h):int((y + rh) * h), int(x * w):int((x + rw) * w)]
    if sub.size == 0:
        return False
    g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    mean = float(g.mean())
    ratio = float((g > 200).mean())
    if mean >= 180.0 and ratio >= 0.30:
        return True
    log.debug("暂停面板未就绪：均值=%.1f 白占比=%.3f", mean, ratio)
    return False


def _wait_pause_panel_ready(timeout: float = 3.0, interval: float = 0.2) -> bool:
    """等暂停面板完全显示（淡入结束）。每轮先作废 P1 快照（否则读同一帧）。

    ★ 2026-12-21（run44）：超时时**留证**——打印 ROI 均值/白占比并落一帧 `pause_notready_*.jpg`。
      离线用真帧验过判据本身没问题（`pause44_before.jpg` 均值 206.0 白占比 0.739 ⇒ ready；
      ESC 后 1.05s 就 ready）⇒ run44 那次 3 秒一直 False 的现场没有证据，先补上再定位。
    """
    import time as _t

    t0 = _t.monotonic()
    while _t.monotonic() - t0 < timeout:
        _obs_invalidate()
        if _pause_panel_ready():
            return True
        _t.sleep(interval)
    try:
        _fr = _frame_grab()
        if _fr is not None:
            import cv2 as _cv
            import pathlib as _pl

            _h, _w = _fr.shape[:2]
            _x, _y, _rw, _rh = PAUSE_BAR_ROI
            _sub = _fr[int(_y * _h):int((_y + _rh) * _h), int(_x * _w):int((_x + _rw) * _w)]
            _g = _cv.cvtColor(_sub, _cv.COLOR_BGR2GRAY)
            log.warning("暂停面板等 %.1fs 仍未就绪：ROI 均值=%.1f 白占比=%.3f",
                        timeout, float(_g.mean()), float((_g > 200).mean()))
            _p = (_pl.Path(__file__).resolve().parents[5] / "debug" / "shots"
                  / ("pause_notready_%s.jpg" % _t.strftime("%Y%m%d-%H%M%S")))
            _p.parent.mkdir(parents=True, exist_ok=True)
            _cv.imwrite(str(_p), _fr)
            log.warning("暂停未就绪帧已存：%s", _p)
    except Exception as exc:                       # noqa: BLE001
        log.debug("暂停未就绪留证失败：%s", exc)
    return False

def _click_reset_button(text: str, crop, exact: bool = True,
                        max_len: int | None = None,
                        exclude: tuple = ()) -> bool:
    """在指定区域里找到**按钮文字**并点它。

    ★★ 2026-11-30 作者实测纠正：「弹窗里我点的是『…确定继续进度吗？』这段**正文**，
      不是『继续进度』按钮」。根因是原来用**子串匹配**（`text in t`）——
      正文里含有「继续进度」四个字就会被当成按钮 ⇒ 鼠标一直点正文、界面毫无反应。
      ⇒ 默认改成**精确相等**（去空白后 `t == text`）；只有显式 `exact=False` 才允许包含匹配。
    """
    rows = _ocr_frame_norm()
    if not rows:
        log.warning("重置：自己的帧 OCR 也是空的（text=%r）", text)
        return False
    x1, y1 = crop[0], crop[1]
    x2, y2 = x1 + crop[2], y1 + crop[3]

    def _in_crop(rx, ry) -> bool:
        return x1 <= rx <= x2 and y1 <= ry <= y2

    def _norm(t: str) -> str:
        return (t or "").replace(" ", "").replace("\u3000", "").strip()

    want = _norm(text)
    excl = tuple(_norm(x) for x in exclude)

    def _ok(txt: str) -> bool:
        nt = _norm(txt)
        if not nt or any(x and x in nt for x in excl):
            return False
        if max_len is not None and len(nt) > max_len:
            return False
        return nt == want if exact else want in nt

    cand = [(rx, ry, t) for (t, rx, ry) in rows if _in_crop(rx, ry) and _ok(t)]
    if not cand and exact:
        # 精确匹配不到：打印该区域内的文字，便于判断是"按钮没出现"还是"文字被拆开"
        inside = [(t, round(rx, 3), round(ry, 3)) for (t, rx, ry) in rows if _in_crop(rx, ry)]
        log.warning("重置：区域 %r 内没有**精确等于**「%s」的文字；区域内文字=%r",
                    crop, text, [t for (t, _rx, _ry) in inside][:8])
        return False
    if not cand:
        return False
    cand.sort(key=lambda p: abs(p[0] - (x1 + x2) / 2) + abs(p[1] - (y1 + y2) / 2))
    rx, ry, t = cand[0]
    log.info("重置：点「%s」@(%.3f, %.3f)", t, rx, ry)
    try:
        from sr_od.app.div_uni.m7a_port import recorder as _rec

        _rec.record("click", None, text=t, rx=round(rx, 3), ry=round(ry, 3))
    except Exception:                        # noqa: BLE001
        pass
    # ★ 2026-12-18（作者 00:2x）：点「暂离」**之前**存一帧（画上点击点 + 该区域框）——
    #   之前 `leave_noeffect_*.jpg` 是**点完**才拍的（画面已是 in_run），看不出那一下点落在哪。
    if "暂离" in (text or ""):
        try:
            import cv2 as _cv2
            import pathlib as _pl
            import time as _tm

            _fr = _frame_grab()
            if _fr is not None:
                _im = _fr.copy()
                _h, _w = _im.shape[:2]
                _px, _py = int(rx * _w), int(ry * _h)
                _cv2.circle(_im, (_px, _py), 18, (0, 0, 255), 3)
                _cv2.line(_im, (_px - 30, _py), (_px + 30, _py), (0, 0, 255), 2)
                _cv2.line(_im, (_px, _py - 30), (_px, _py + 30), (0, 0, 255), 2)
                _cv2.rectangle(_im, (int(x1 * _w), int(y1 * _h)), (int(x2 * _w), int(y2 * _h)), (0, 255, 0), 2)
                _sd = _pl.Path(__file__).resolve().parents[5] / "debug" / "shots"
                _sd.mkdir(parents=True, exist_ok=True)
                _sp = _sd / ("leave_target_%s.jpg" % _tm.strftime("%Y%m%d-%H%M%S"))
                _cv2.imwrite(str(_sp), _im)
                log.info("重置：暂离点击前存帧 %s（点=(%.3f, %.3f) 框=%r）", _sp, rx, ry, crop)
        except Exception as _e_lt:          # noqa: BLE001
            log.debug("暂离点击前存帧失败：%s", _e_lt)

    _send_click_norm(rx, ry)
    return True



def _reset_position_closed(timeout: float = 60.0, want_stage: bool = True):
    """**闭环重置位置**：ESC → 暂离 → （终端 F）→ 开始游戏 → 继续进度。

    与旧实现的区别（作者 2026-11-28 指出的两个问题）：
      1. **慢**：旧版每步 `sleep(4)`/`sleep(7)`；这里改成**每 0.18 秒轮询界面**，
         一旦看到预期界面立刻进行下一步 ⇒ 通常 8~15 秒完成，而不是 26~34 秒；
      2. **不知成功**：旧版点完就报"成功"；这里每一步都必须**看到预期的界面变化**，
         最后必须重新读到阶段行才算成功，否则返回失败原因。

    返回 ``(ok, detail)``。
    """
    import time as _t

    from sr_od.app.div_uni.m7a_compat import auto

    global _DOOR_STEP_PREV
    _DOOR_STEP_PREV = None
    t0 = _t.monotonic()
    last_action = 0.0
    last_kind = None
    # ★ 实机教训（2026-11-28 17:1x）：如果一开始就**不在局内**（在模式选择/终端前），
    #   那么"进到局内"本身就是成功 —— 强行再暂离一次会把刚进的局又退出。
    started_in_run = (_screen_kind() == "in_run")
    # ★ 实机教训（2026-11-28 17:1x）：点「继续进度」后进局要 3~5 秒，期间界面是 unknown；
    #   若这时按 ESC，会把暂停面板打开（结束后界面=pause）。所以动作之后的过渡期只轮询。
    expect_until = 0.0
    ESC_IN_TRANSITION_GRACE = 4.0
    #: 「连续 unknown 超过这么久」才允许按 ESC 试探（进局加载实测 3~6 秒）
    UNKNOWN_ESC_AFTER = 8.0
    unknown_since = None
    #: 在"差分宇宙主页面"停留超过这么久还没看到「继续进度」⇒ 允许再点一次「开始游戏」
    DU_HOME_START_RETRY_AFTER = 6.0
    du_home_since = None
    acts = {"esc": 0, "leave": 0, "f": 0, "start": 0, "resume": 0}
    history: list[str] = []
    # ★ 2026-11-30（仿真发现）：不能用"等界面变化"的单一 pending —— 点了「开始游戏」后
    #   界面变成模式选择页，但真实判定**仍然是 du_home** ⇒ 若用 pending 会把「继续进度」也一并锁死。
    #   改成**按按钮的冷却**：同一个按钮 2.5 秒内不许再点，不同按钮互不影响。
    _du_last: dict[str, float] = {}

    def _du_ready(btn: str, gap: float = 2.5) -> bool:
        return (_t.monotonic() - _du_last.get(btn, 0.0)) > gap
    _inrun_esc_done = 0         # in_run 下 ESC 的防抖计数
    _inrun_esc_pending = False
    _inrun_esc_at = 0.0         # ★ 2026-12-17：上一次按 ESC 的时刻（2s 内 kind 没变 ⇒ 解锁重发）
    _leave_clicks = 0           # ★ 2026-12-17（run20 16:17）：点过几次「暂离」
    _leave_retry = 0            # ★ 2026-12-17：因「暂离」没生效而重开暂停面板重点的次数（≤2）
    _last_leave_shot = None     # ★ 2026-12-17：点「暂离」那一瞬间的帧（没生效时落盘取证）
    _menu_esc_done = 0          # 修 1：phone_menu 只按有限次
    _menu_esc_pending = False   # 上一次 ESC 还没看到界面变化 ⇒ 不许再按

    def _act_allowed() -> bool:
        return _t.monotonic() - last_action >= RESET_ACTION_GAP

    while _t.monotonic() - t0 < timeout:
        # ★ 2026-12-21（run44/45 根因）：轮询必须先作废 P1 快照 —— `_screen_kind()` 读 `_OBS` 帧；
        #   ESC 只在动作钩子里作废一次，之后每轮 poll 都读同一张「ESC 后 0.1s 的淡入帧」(in_run)
        #   ⇒ 2s 判「没反应」⇒ 重发 ESC（toggle）把刚开的面板关掉 ⇒「pause 等 3s 未就绪」/
        #   「ESC 按了 3 次都没反应」。实测（13:54 探针）：同一步内 7 次 `_screen_kind()` 全 in_run
        #   （1.91s），`_obs_invalidate()` 一次后立刻 pause。
        _obs_invalidate()
        kind = _screen_kind()
        if kind != last_kind:
            if last_kind == "phone_menu" and kind != "phone_menu":
                _menu_esc_pending = False      # 界面真的变了 ⇒ 解锁
            if last_kind == "in_run" and kind != "in_run":
                _inrun_esc_pending = False
            if last_kind == "du_home" and kind != "du_home":
                _du_last.clear()               # 界面真的变了 ⇒ 全部解锁
            unknown_since = None if kind != "unknown" else _t.monotonic()
            du_home_since = None if kind != "du_home" else _t.monotonic()
            history.append(kind)
            log.info("重置：界面=%s（%0.1fs）", kind, _t.monotonic() - t0)
            last_kind = kind

        if kind == "in_run":
            _entered = acts["resume"] or acts["start"] or started_in_run is False
            _cycled = acts["leave"] >= 1 and acts["resume"] >= 1
            if want_stage and (started_in_run is False or _cycled):
                # 已经暂离+继续过一次，且回到局内 ⇒ 成功
                global _last_reset_at
                _last_reset_at = _t.monotonic()
                _decide("reset_position", result="ok", elapsed=round(_t.monotonic() - t0, 1),
                        acts=acts, trail=history[-6:])
                _receipt({"kind": "reset", "from": history[0] if history else None},
                         "esc/leave/f/start/resume",
                         {"stage": _ocr_line(RESET_CROP_STAGE), "elapsed": round(_t.monotonic() - t0, 1)},
                         "success", acts=acts)
                # ★ 2026-12-13（作者裁决 A）：**重置成功 ⇒ 清掉本区的"盲走找 F"计数**。
                #   实测 21:06：重置后第 1 步直接显示 4/12（沿用了重置前的计数），
                #   角色已回到区域起点，预算却少了 3 步 ⇒ 12 步永远走不满。
                try:
                    _bk = _current_area_key() or ""
                    if _bk:
                        _d_bw = _load_blind_walk()
                        if _d_bw.pop(_bk, None) is not None:
                            _save_blind_walk(_d_bw)
                        _BLIND_WALK_COUNT.pop(_bk, None)
                        log.info("重置后已清零本区盲走计数（%s）", _bk)
                except Exception as exc:              # noqa: BLE001
                    log.debug("重置后清零盲走计数失败：%s", exc)
                log.info("重置完成：%.1fs（ESC %d / 暂离 %d / F %d / 开始 %d / 继续 %d）",
                         _t.monotonic() - t0, acts["esc"], acts["leave"], acts["f"],
                         acts["start"], acts["resume"])
                return True, "ok"
            # ★ 2026-12-17（实机 14:09 重置卡死）：那次 ESC 被吞 —— 日志只有 esc=1，之后 95s 一直在 in_run
            #   空转（`_inrun_esc_pending` 要等 kind 变才解锁，kind 不变就再也按不了）。
            #   现在：按后 **2s 内 kind 没变 ⇒ 解锁重发**（最多 3 次）；3 次都没反应 ⇒ 提前失败，不再空转到超时。
            # ★ 2026-12-21（作者裁 C）：阈值 2.0 → 3.0 —— 实测 ESC→暂停面板可读 1.2~1.9s，2.0 太贴边（配合上面每轮 `_obs_invalidate()` 才有意义）。
            if _inrun_esc_pending and (_t.monotonic() - _inrun_esc_at) >= 3.0:
                log.warning("重置：按 ESC 后 %.1fs 界面仍=%s（第 %d 次没反应）⇒ 解锁重发",
                            _t.monotonic() - _inrun_esc_at, kind, _inrun_esc_done)
                _inrun_esc_pending = False
                if _inrun_esc_done >= 3:
                    log.warning("重置：in_run 下 ESC 按了 3 次都没反应 ⇒ 提前退出（不再空转）")
                    _decide("reset_position", result="esc_no_effect")
                    return False, "ESC_NO_EFFECT"
            # ★ 2026-12-17（run20 实机 16:17）：「暂离」点了却没离开 —— 面板被关掉、0.8s 后 `_screen_kind()`
            #   又是 in_run（`leave=1` 但 `resume=0`）。以前这里继续按 ESC 计数 ⇒ 3 次『没反应』提前退出。
            #   现在：重开暂停面板再点一次「暂离」（≤2 次）；ESC 计数清零重来。
            if (_leave_clicks >= 1 and acts["resume"] == 0 and _leave_retry < 2
                    and _t.monotonic() >= expect_until and _act_allowed()):
                _leave_retry += 1
                log.warning("重置：点过「暂离」（%d 次）仍停在 in_run ⇒ 重开暂停面板再点（第 %d 次）",
                            _leave_clicks, _leave_retry)
                try:
                    import cv2 as _cv2
                    import pathlib as _pl
                    _shot_dir = _pl.Path(__file__).resolve().parents[5] / "debug" / "shots"
                    _shot_dir.mkdir(parents=True, exist_ok=True)
                    _shot_p = _shot_dir / ("leave_noeffect_%s.jpg" % _t.strftime("%Y%m%d-%H%M%S"))
                    if _last_leave_shot is not None:
                        _cv2.imwrite(str(_shot_p), _last_leave_shot)
                        log.warning("重置：暂离点了没生效 ⇒ 存帧 %s（点走的是它）", _shot_p)
                    else:
                        log.warning("重置：暂离点了没生效，但没抓到点击时的帧")
                except Exception as _e_shot:        # noqa: BLE001
                    log.debug("暂离没生效存帧失败：%s", _e_shot)
                _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True)
                acts["esc"] += 1
                _inrun_esc_done = 0
                _inrun_esc_pending = False
                last_action = _t.monotonic()
                expect_until = last_action + ESC_IN_TRANSITION_GRACE
                _t.sleep(RESET_POLL)
                continue
            # ★ 2026-12-17（实机 14:24 run18）：点完「暂离」后 ~0.9s 读到的还是 in_run（过渡还没开始/刚开始），
            #   0.5s 后又按了 ESC ⇒ 打断过渡 ⇒ 一直 in_run ⇒ 误判 ESC 无响应（3 次）⇒ 提前退出。
            #   过渡保护期（expect_until，动作后 4s）内**不许再按 ESC**。
            if (_inrun_esc_done < 3 and not _inrun_esc_pending and _act_allowed()
                    and _t.monotonic() >= expect_until):
                log.info("重置：按 ESC（第 %d/3 次，界面=%s）", _inrun_esc_done + 1, kind)
                _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True)
                acts["esc"] += 1
                _inrun_esc_done += 1
                _inrun_esc_pending = True
                _inrun_esc_at = _t.monotonic()
                last_action = _inrun_esc_at
        elif kind == "main":
            # ★ 2026-12-21（run40 实机）：玩家手动离开对局 ⇒ 界面=main（局外）。
            #   重置没有意义（原来落进 else=unknown 空等 90s）；直接交回主循环，
            #   下一步 kind==main 分支会走入口链（navigate_to_mode_select）回局内。
            _decide("reset_position", result="in_main", trail=history[-6:])
            return False, "IN_MAIN（人在局外）⇒ 交给入口链"

        elif kind == "settle_report":
            # ★ 2026-12-21（run52 08:16~08:17）：结算报告页不是 unknown —— 原来没有分支、落 else 空等 90s。
            _decide("reset_position", result="settle_report", trail=history[-6:])
            return False, "SETTLE_REPORT（结算报告页）⇒ 交给主循环收尾"
        elif kind == "pause":
            if _act_allowed():
                # ★ 2026-12-18（run30）：面板淡入未完成时点「暂离」= 点空（还关面板）。先等它完全不透明。
                if not _wait_pause_panel_ready(3.0):
                    log.info("重置：暂停面板还在淡入（未就绪）⇒ 本轮不点「暂离」")
                else:
                    if not _click_reset_button("暂离", RESET_CROP_PAUSE_WIDE):
                        _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True)        # 面板没读到就再开一次
                        acts["esc"] += 1
                    else:
                        acts["leave"] += 1
                        _leave_clicks += 1
                        _last_leave_shot = _frame_grab()   # 取证：点「暂离」当时的画面
                    last_action = _t.monotonic()
                    expect_until = last_action + ESC_IN_TRANSITION_GRACE

        elif kind == "phone_menu":
            # ★ 修 1（2026-11-30）：在世界里 ESC 是"开/关手机菜单"的**切换**键 ——
            #   原来每 0.8 秒按一次 ⇒ 界面没变就继续按 ⇒ 疯按（作者看到的就是这个）。
            #   现在：按一次后**必须**等到 kind 变化才允许再按，且最多按 2 次。
            if _menu_esc_done < 2 and not _menu_esc_pending and _act_allowed():
                _send_key_raw("esc", up=False); time.sleep(0.05); _send_key_raw("esc", up=True)
                acts["esc"] += 1
                _menu_esc_done += 1
                _menu_esc_pending = True
                last_action = _t.monotonic()
                expect_until = last_action + ESC_IN_TRANSITION_GRACE
                log.info("重置：关掉世界手机菜单（ESC 第 %d/2 次）", _menu_esc_done)

        elif kind == "reward_panel":
            # 右上角 X（实测 0.944, 0.312）；关闭后回到差分宇宙主页
            if _act_allowed():
                log.info("重置：关闭积分奖励面板（点右上角 X）")
                _send_click_norm(0.944, 0.312)
                acts["leave"] += 1
                last_action = _t.monotonic()
                expect_until = last_action + ESC_IN_TRANSITION_GRACE

        elif kind == "kicked":

            # 被顶下线：点「确认」回登录页（下一步自动走 login 分支）

            if _act_allowed():

                if _click_reset_button("确认", (0.0, 0.0, 1.0, 1.0)):

                    acts["leave"] += 1

                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE * 3

                else:

                    log.warning("重置：被顶下线弹窗没点到「确认」")

                last_action = _t.monotonic()

        elif kind == "item_desc":
            # 道具说明框：点右上角 X 关闭（实测 X 在 (0.76, 0.29)）
            if _act_allowed():
                _send_click_norm(0.76, 0.29)
                acts["leave"] += 1
                expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE * 3
                last_action = _t.monotonic()

        elif kind == "supply_popup":
            # 列车补给：**点下方**领取（作者 2026-12-01 纠正）
            #   ⚠️ 别点屏幕中央：补给弹窗中央是「星琼」图标，点了会弹出道具说明框（实测踩过）。
            if _act_allowed():
                _send_click_norm(0.50, 0.88)
                acts["leave"] += 1
                expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE * 3
                last_action = _t.monotonic()

        elif kind == "login":

            # 登录页：**两种按钮**都要认（作者 2026-12-01 裁定 A + 修正）
            #   ① 未登录：「点击进入」
            #   ② 已登录：「开始游戏」⇒ 点它**之后会进到「点击进入」那个界面**（作者告知）
            #   实测：只找「点击进入」时，已登录的登录页会一直等不到目标 ⇒ 空转 2 分钟没动作。
            #   注：**不点「星穹列车」**（那是区服名，点了可能弹区服列表）。

            if _act_allowed():

                _hit = _click_reset_button("点击进入", (0.0, 0.0, 1.0, 1.0))

                if not _hit:
                    _hit = _click_reset_button("开始游戏", (0.0, 0.0, 1.0, 1.0))


                if _hit:

                    acts["start"] += 1

                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE * 3

                else:

                    log.warning("重置：登录页没点到「点击进入/开始游戏」")

                last_action = _t.monotonic()

        elif kind == "world_entrance":
            # 在世界的差分宇宙入口：按 F 打开差分宇宙界面（下一步会出现「继续进度」）
            if _act_allowed():
                _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True)
                acts["f"] += 1
                last_action = _t.monotonic()
                expect_until = last_action + ESC_IN_TRANSITION_GRACE
                log.info("重置：世界入口按 F 进差分宇宙界面")

        elif kind == "du_confirm":
            # 确认继续进度（整帧区域内找「确认」并点）
            if _act_allowed():
                if _click_reset_button("确认", (0.0, 0.0, 1.0, 1.0),
                                       exact=False, max_len=4, exclude=("取消",)):
                    acts["leave"] += 1        # 计入"推进"
                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE
                else:
                    log.warning("重置：du_confirm 里没点到「确认」")
                last_action = _t.monotonic()

        elif kind == "du_mode_select":
            # ★ 2026-12-17（判据归属修正后它成了独立状态）：状态表出边 = 点「继续进度」（→ du_confirm）
            #   原来模式选择页被误判 du_home ⇒ 靠 du_home 分支的「继续进度」顺带处理。
            if _act_allowed():
                if _click_reset_button("继续进度", RESET_CROP_RESUME):
                    acts["resume"] += 1
                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE
                else:
                    log.warning("重置：du_mode_select 里没点到「继续进度」")
                last_action = _t.monotonic()

        elif kind == "du_detail":
            # ★ 2026-12-30（作者：已知界面补进状态机）：差分宇宙详情页 ⇒ 点「启动「差分宇宙」/ 进入星阶模式」
            #   （复用 ui_flow 的同一动作；不另写点击）
            if _act_allowed():
                from sr_od.app.div_uni.m7a_port import ui_flow as _UF_rd

                if bool(_UF_rd._act(("text", "challenge"))):
                    acts["start"] += 1
                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE
                else:
                    log.warning("重置：du_detail 里没点到「启动 / 进入星阶模式」")
                last_action = _t.monotonic()

        elif kind == "du_home":
            # ★★ 2026-11-30 离线仿真抓到的 bug：点进模式选择页后界面仍判 du_home，
            #   于是「开始游戏」被**反复点击 24168 次**（仿真里 8 秒内）。
            #   修法同 ESC：点过一次后必须等界面变化才允许再点，且每种按钮最多 2 次。
            if _act_allowed():
                # ★ 2026-12-17：大厅(du_home)的「继续进度」实测在右下 (0.88,0.90) ∈ RESET_CROP_START
                #   （du_home_cycle_lobby.png）；原来用了 RESET_CROP_RESUME（模式选择页的左侧）⇒ 点不到。
                if _du_ready("继续进度") and _click_reset_button("继续进度", RESET_CROP_START):
                    acts["resume"] += 1
                    _du_last["继续进度"] = _t.monotonic()
                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE
                elif (acts["start"] < 2 and _du_ready("开始游戏")
                      and _click_reset_button("开始游戏", RESET_CROP_START)):
                    acts["start"] += 1
                    _du_last["开始游戏"] = _t.monotonic()
                    expect_until = _t.monotonic() + ESC_IN_TRANSITION_GRACE
                last_action = _t.monotonic()

        elif kind == "terminal":
            if _act_allowed():
                _send_key_raw("f", up=False); time.sleep(0.05); _send_key_raw("f", up=True)
                acts["f"] += 1
                last_action = _t.monotonic()
                expect_until = last_action + ESC_IN_TRANSITION_GRACE

        else:                                # unknown：过渡期内**什么都不做**，只轮询
            if unknown_since is None:
                unknown_since = _t.monotonic()
            _unk_for = _t.monotonic() - unknown_since
            if _t.monotonic() < expect_until or _unk_for < UNKNOWN_ESC_AFTER:
                _t.sleep(RESET_POLL)
                continue
            # ★ 2026-11-30（作者裁定）：unknown 一律**只等待**。
            #   原来在这里按 ESC，在世界里等于"开/关手机菜单" ⇒ 死循环（实测 esc:2、轨迹只有 unknown）。
            if _t.monotonic() - (unknown_since or _t.monotonic()) > UNKNOWN_ESC_AFTER * 3:
                log.warning("重置：unknown 持续过久（%.0fs），本状态不做任何按键",
                            _t.monotonic() - unknown_since)

        # ★ 2026-11-30：原来只在 kind **变化时**打印 ⇒ 卡住时看不到每一轮的状态。
        #   现在每 5 轮打印一次（含当前 kind 与已执行动作数），用来定位"判不出 pause"
        #   还是"判出来了但点击没生效"。
        _reset_tick = locals().get("_reset_tick", 0) + 1
        if _reset_tick % 5 == 0:
            log.info("重置轮次 %d：界面=%s，动作=%s", _reset_tick, kind, acts)
        _t.sleep(RESET_POLL)

    detail = f"timeout {timeout:.0f}s，最后界面={last_kind}，动作={acts}，轨迹={history[-8:]}"
    _decide("reset_position", result="fail", detail=detail, acts=acts, trail=history[-8:])
    _receipt({"kind": "reset", "from": history[0] if history else None},
             "esc/leave/f/start/resume", {"detail": detail}, "exhausted", acts=acts)
    log.warning("重置未完成：%s", detail)
    # ⑤b：自动恢复不了 ⇒ 叫人（冷却 10 分钟，避免邮件风暴）
    _notify_human("重置位置失败", detail)
    return False, detail


_LOOP_PROF = bool(os.environ.get("OD_LOOP_PROFILE"))


def _loop_prof_write(rec: dict) -> None:
    """★ 2026-12-29（优化 1 的度量）：主循环每轮分段耗时 → debug/loop_profile.jsonl（OD_LOOP_PROFILE=1 时）。"""
    try:
        import json as _json
        from pathlib import Path as _Path

        _p = _Path(__file__).resolve().parents[5] / "debug" / "loop_profile.jsonl"
        _p.parent.mkdir(parents=True, exist_ok=True)
        with open(_p, "a", encoding="utf-8") as _f:
            _f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:                      # noqa: BLE001
        pass


def _our_loop(self, max_minutes: float = 120.0,
              max_runs: int = 0) -> bool:
    """自研主循环：OCR 阶段行分发 + **显式状态机**（M2）。

    ``max_runs``（2026-12-22 作者）：**最多打几局**。0 = 不限（按 ``max_minutes`` 预算一直跑，
    应用/旧入口默认不变）；``run_continuous.py --max-runs`` 默认 1 ⇒ 默认**一局就停**。
    计数：看到结算页（settle_report）⇒ 本局结束；回到大厅（world=LOBBY）计 1 局；
    打满就在大厅结束（不点「开始游戏」、不再自动开下一局）。


    与旧版的区别（M2，2026-11-25）：
      * 每轮把"看到的"归纳成 ``(world, task, stage)`` 三元组喂给 ``fsm.Machine``；
      * 同一三元组停留超过该状态时限 ⇒ 输出**卡住诊断**（耗时 + 全部判据证据 + 推断原因），
        并写进 M0 的 session（事件 + 事故快照），供事后 10 分钟定位；
      * 同一状态连续两次卡住 ⇒ **强制重置位置**（续档重进），不再干等。

    沿用旧版两条已有结论：
      1. 上游 ``check_stage()`` 用 ``stage.png`` 当门槛，本机 4K 下只有 0.16 ⇒ 改用 OCR 阶段行；
      2. 面板处理复用上游 ``check_click_close / check_title / check_auto_battle /
         check_click_return``（后者负责收尾并置 ``end_loop``）。
    """
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import fsm as _fsm

    started = time.monotonic()
    last_key = None
    quiet = 0
    machine = _fsm.Machine(log_fn=lambda msg: log.info("%s", msg))
    stuck_hits = 0
    #: 连续"结论完全相同"的步数（作者裁定 C：达到 SAME_STEP_LIMIT 判卡住）
    _same_steps = 0
    _prev_step_sig = ""
    _prev_progress_sig = ""        # 上一步的进展指纹（C 服从 A：指纹变了就不算重复）
    # 昂贵判据（YOLO/模板）节流：1.5 秒刷新一次，避免把主循环拖成 5 秒/轮
    cache = {"t": 0.0, "door": False, "size": None, "f": False,
             "icon": False, "enemy": False, "panel": None}
    # ★ 2026-12-22（作者：「为什么跑完一局又自动开下一局，我明明没下指令」）：`max_runs` 计数。
    #   0 = 不限（按时间预算一直跑；应用/旧入口默认不变）；run_continuous.py 的 --max-runs 默认 1。
    #   口径：看到结算页 settle_report ⇒ 本局结束；回到大厅（world=LOBBY）计 1 局；
    #   打满 max_runs 就在大厅结束（不点「开始游戏」、不再自动开下一局）。
    _runs_done = 0
    _settle_seen = False

    def refresh(panel_name, stage_text=None):
        now = time.monotonic()
        cache["panel"] = panel_name
        if now - cache["t"] < 1.5:
            return
        cache["t"] = now
        # ★ 2026-12-31（优化 ②，作者「按顺序来」）：loop_profile 细分计时（**只加日志不改行为**）——
        #   refresh 里 门检测/提示/图标/敌人 各多少秒，写到 `_pf`（OD_LOOP_PROFILE=1 时）。
        _rf_t = time.perf_counter()
        try:
            box = _door_box(self)
        except Exception:                    # noqa: BLE001
            box = None
        _rf_door = time.perf_counter() - _rf_t
        _rf_t = time.perf_counter()
        cache["door"] = box is not None
        cache["size"] = None
        if box:
            (x1, y1), (x2, y2) = box
            cache["size"] = (int(x2 - x1), int(y2 - y1))
        # 2026-11-25 09:14 自己的 bug：曾写成 `fn(self) if key_name == "enemy" else fn()`，
        # 但 `_see_enemy()` 是**无参**模块函数 ⇒ TypeError 被 except 吞掉 ⇒ 敌人永远记"无"，
        # 诊断会失真。三个判据统一按"无参"调用。
        _rf_sub = {}
        for key_name, fn in (("f", _f_prompt), ("icon", _door_icon), ("enemy", _see_enemy)):
            if key_name == "enemy" and not _should_check_enemy(stage_text):
                # ★ 2026-12-23（优化 #1-D）：刚见过睁眼门 ⇒ 本区已清完 ⇒ 无怪可判（跳过 ~1.08 s 两级 OCR）
                cache["enemy"] = False
                continue
            _rf_tk = time.perf_counter()
            try:
                cache[key_name] = bool(fn())
            except Exception as exc:         # noqa: BLE001
                log.debug("判据 %s 取值失败：%s: %s", key_name, type(exc).__name__, exc)
                cache[key_name] = False
            _rf_sub[key_name] = time.perf_counter() - _rf_tk
        if _pf is not None:
            _pf["rf_door"] = round(_rf_door, 3)
            _pf["rf_f"] = round(_rf_sub.get("f", 0.0), 3)
            _pf["rf_icon"] = round(_rf_sub.get("icon", 0.0), 3)
            _pf["rf_enemy"] = round(_rf_sub.get("enemy", 0.0), 3)

    def world_of(in_run_now, has_stage):
        if in_run_now:
            return _fsm.WORLD_IN_RUN if has_stage else _fsm.WORLD_IN_RUN_NO_STAGE
        try:
            cur = screen.current_screen()
        except Exception:                    # noqa: BLE001
            cur = "unknown"
        return {
            "divergent_main": _fsm.WORLD_LOBBY,
            "mode_select": _fsm.WORLD_MODE_SELECT,
            "divergent__normal": _fsm.WORLD_MODE_SELECT,
            "divergent__cycle": _fsm.WORLD_MODE_SELECT,
            "main": _fsm.WORLD_MAIN,
        }.get(cur, _fsm.WORLD_UNKNOWN)

    log.info("进入自研主循环（M2：OCR 分发 + 状态机诊断；上限 %.0f 分钟）", max_minutes)
    _pf = None
    _sig_ev_cache = {"t": 0.0, "v": -1}     # ★ 2026-12-29（优化 4）：事件框 YOLO 节流缓存
    # ★ 2026-12-31 晚（作者「看异常/先量」）：obs 的 `_stage_text()` 全屏回退计数（原因+耗时）——
    #   2 局 loop_profile：obs 内其它 0.82 s/轮、31% 的轮 >1 s（这些轮均 2.09 s），几乎全是它。
    _obs_fb_n = [0]
    while time.monotonic() - started < max_minutes * 60:
        _pf_tick = time.perf_counter()
        if _LOOP_PROF and _pf is not None:
            _pf["total"] = round(_pf_tick - _pf.get("t0", _pf_tick), 3)
            _loop_prof_write(_pf)
        _pf = {"t0": _pf_tick} if _LOOP_PROF else None
        if self.end_loop:
            machine.update(_fsm.Obs(world=_fsm.WORLD_SETTLING, action="end_loop 已置位"))
            log.info("主循环结束标志已置位，result=%r", self.result)
            return bool(self.result)

        # ---- ① 面板（模态界面优先）----
        panel_name = None
        _p_done = {}                     # ★ 2026-12-31 晚：4 个面板检查各自耗时（loop_profile 细分）
        try:
            _pt = time.perf_counter()
            _pc = _dismiss_panel_verified(self, "main_loop")
            _p_done["p_dismiss"] = time.perf_counter() - _pt
            if _pc:
                panel_name = "点击空白处关闭"
            else:
                _pt = time.perf_counter()
                _pc = self.check_title(only_legacy=True)
                _p_done["p_title"] = time.perf_counter() - _pt
                if _pc:
                    panel_name = "标题界面"
                else:
                    _pt = time.perf_counter()
                    _pc = self.check_auto_battle()
                    _p_done["p_auto"] = time.perf_counter() - _pt
                    if _pc:
                        panel_name = "自动战斗"
                    else:
                        _pt = time.perf_counter()
                        _pc = self.check_click_return()
                        _p_done["p_return"] = time.perf_counter() - _pt
                        if _pc:
                            panel_name = "结算返回"
        except Exception as exc:             # noqa: BLE001
            # ★ 2026-12-15：之前只打了一行 type+msg，17:14 的 ValueError 没法定位（被吞）
            import traceback as _tb_panel
            log.warning("面板检查异常：%s: %s\n%s", type(exc).__name__, exc,
                        _tb_panel.format_exc())

        # ★ 2026-11-25 19:0x 实机：按 F 触发交互后会弹「造物调试台/选择拟造物品」右侧面板，
        #   而按 F 的路径不止一条（_approach_target / _walk_into_door / _walk_until_f_or_stage），
        #   只在事件区分支里关会漏。**统一放到主循环每轮检查**：看到关闭按钮就点掉。
        if panel_name is None:
            try:
                _pos = _event_close_pos()
            except Exception:            # noqa: BLE001
                _pos = None
            if _pos is not None:
                from sr_od.app.div_uni.m7a_compat import auto as _auto

                log.info("主循环：看到事件面板关闭按钮 @%r ⇒ 点击", _pos)
                _auto.click_element_with_pos(_pos)
                panel_name = "事件面板（主循环）"
                time.sleep(1.2)

        # ---- ①.5 站点选择 ----
        # ★ 2026-12-14（FMEA M1，闸门 ㉖ 逼出来的）：**这里删掉了** _our_loop 自带的站点分支。
        #   它在 `flow_step_once` 之前抢跑，用的还是盲点版 `_pick_station` ⇒ 2/13 进冒险。
        #   现在唯一入口是 `_flow_step_once_raw` 里的 `_handle_station_select()`（读卡名+优先级）。

        # ---- ①.7 事件页 gate 已删（G4-1，2026-12-16 作者裁定 A）----
        #   原来这里 `if not _stage_text() and _is_event_page(): _handle_event_ui(); continue`
        #   抢在 flow 前面；现在阶段行缺失也交给 ⑤ 的 `flow_step_once()`（event_panel 分支）。

        if _pf is not None:
            for _pk, _pv in _p_done.items():
                _pf[_pk] = round(_pv, 3)
            _pf["panels"] = round(time.perf_counter() - _pf["t0"], 3)
        # ---- ② 观测 ----
        # ★ 2026-12-21（性能，作者「先做优化」#1）：步前观测先开快照，阶段行用**我们自己的帧**
        #   的裁剪 OCR（`_stage_text_from_frame`，~0.3s，同 `_screen_kind` 用的那条）而不是 auto 通道
        #   （实测 2.94s）；随后的 `flow_step_once()` 沿用同一帧（`_obs_begin()` 在已 active 时不清空）。
        #   裁剪 OCR 读不出时仍回退旧通道 `_stage_text()`（行为不变）。
        _obs_begin()
        _frm_l = _frame_grab()
        text = _norm_stage_text(_stage_text_from_frame(_frm_l) or "")
        if _pf is not None:
            _pf["obs_crop"] = round(time.perf_counter() - _pf["t0"], 3)
        # ★ 2026-12-30（优化 6，作者「做」）：**只在「裁 OCR 没读到」或「读到像阶段行的残串」时才回退旧通道**
        #   （`_stage_text()` 是 auto 通道 + 全屏 OCR 兜底，慢）。原条件 `_parse_stage(text) is None`
        #   ⇒ 选择页/站点卡/事件/未知界面（裁区读到的是标题文字、不是阶段行）也每轮白跑一次 `_stage_text()`。
        _obsfb_t0 = time.perf_counter()
        _obsfb_why = ""
        if _parse_stage(text) is None and (not text or "位面" in text or "/" in text):
            _obsfb_why = "空" if not text else ("位面残串" if "位面" in text else "残串")
            text = _stage_text()
        _obsfb_s = time.perf_counter() - _obsfb_t0
        if _pf is not None:
            _pf["obs_fb"] = 1 if _obsfb_why else 0
            if _obsfb_why:
                _pf["obs_fb_s"] = round(_obsfb_s, 3)
        if _obsfb_why:
            _obs_fb_n[0] += 1
            log.info("obs 回退 _stage_text：原因=%s 耗时=%.2fs（本循环第 %d 次）",
                     _obsfb_why, _obsfb_s, _obs_fb_n[0])
        key = _parse_stage(text)
        if _pf is not None:
            _pf["obs"] = round(time.perf_counter() - _pf["t0"], 3)
        try:
            # ★ 2026-12-29（优化 4，作者）：**阶段行解析成功 ⇒ 必在局内** ⇒ 跳过 is_in_run()
            #   （它要模板匹配 IN_RUN_TEMPLATE + 2 次 OCR，~0.2~0.4s/轮）；没阶段行时才问它。
            in_run_now = True if key is not None else screen.is_in_run()
        except Exception:                    # noqa: BLE001
            in_run_now = key is not None
        if _pf is not None:
            _pf["inrun"] = round(time.perf_counter() - _pf["t0"], 3)
        if panel_name:
            quiet = 0
            refresh(panel_name, text)
        elif key is not None:
            refresh(None, text)
        world = world_of(in_run_now, key is not None)
        if _pf is not None:
            _pf["refresh"] = round(time.perf_counter() - _pf["t0"], 3)
        # ★ 2026-12-22：一局结算完回到大厅 ⇒ 第 N 局完成；到上限就结束（不再自动开下一局）
        if _settle_seen and world == _fsm.WORLD_LOBBY:
            _settle_seen = False
            _runs_done += 1
            log.info("一局结算完成（第 %d 局）⇒ 已回到大厅", _runs_done)
            if max_runs and _runs_done >= max_runs:
                log.info("已打满 max_runs=%d 局 ⇒ 主循环结束（不自动开下一局）", max_runs)
                return True
        # 进展指纹里要用"事件框数"（作者裁定 A）：放在构造 Obs 之前算
        try:
            from sr_od.app.div_uni.m7a_port import event_templates as _et_sig
            # ★ 2026-12-29（优化 4，作者）：事件框 YOLO 只给「进展指纹」用 ⇒ 节流 1.5s（与 refresh 同档），
            #   否则每轮一次 YOLO（~0.2~0.4s）。
            _ev_now = time.monotonic()
            if _sig_ev_cache["t"] and _ev_now - _sig_ev_cache["t"] < 1.5:
                _sig_ev = _sig_ev_cache["v"]
            else:
                _sig_ev = len(_et_sig.find_event_boxes(_frame_grab()) or [])
                _sig_ev_cache["t"] = _ev_now
                _sig_ev_cache["v"] = _sig_ev
        except Exception:                          # noqa: BLE001
            _sig_ev = -1
        if _pf is not None:
            _pf["sigev"] = round(time.perf_counter() - _pf["t0"], 3)
            _pf["misc"] = round(time.perf_counter() - _pf["t0"], 3)
        # 进展指纹先算出来并存进 cache：C（连续同结论）要用它判断"是否真的没进展"
        cache["progress_sig"] = (
            f"{int((cache['size'][0] if cache.get('size') else 0) // 20)}"
            f"|{cache.get('door')}|{_sig_ev}|{'.'.join(key) if key else ''}"
        )
        obs = _fsm.Obs(
            world=world, stage_key=key, stage_text=text,
            door_ok=cache["door"], door_size=cache["size"],
            f_prompt=cache["f"], door_icon=cache["icon"], enemy=cache["enemy"],
            panel=panel_name,
            action=("处理面板：" + panel_name) if panel_name
                   else (f"区域={key[3]}" if key else "等待阶段行"),
            # ★ 2026-12-02（作者裁定 A）：**进展指纹** —— 门宽按 20px 分桶、门态、事件数、阶段行。
            #   任一项变化都算"有进展"，卡住计时器会被重置（治"越走越像卡住"）。
            progress_sig=cache["progress_sig"],
        )
        rec = machine.update(obs)
        if rec:
            _fsm.emit_transition(rec)

        # ---- ③ 卡住自诊断 ----
        rep = machine.stuck()
        if rep:
            log.warning("%s", rep.text())
            _fsm.emit_stuck(rep)
            stuck_hits += 1
        elif machine.escalate(after=60.0):
            # ★ 2026-12-21：**战斗中不强制重置** —— 技能类型标签补进 cues 后，「战斗中 ⇒ 本轮只观察」
            #   是正常等待（战斗本身 50~90s+），但世界态 IN_RUN_NO_STAGE 的 90s 限会把「只观察」判成卡住
            #   ⇒ 强制重置（暂离）在战斗里无效 → 「两种方式都没能回到续档屏」（run41 08:27/08:31 两次）。
            #   战斗中跳过这次强制重置（续观）；等战斗结束（阶段恢复/提示）自然计时重置。
            if _in_battle_now():
                log.info("卡住但仍在战斗中 ⇒ 不强制重置（继续只观察）")
                machine.restart_clock()
            else:
                # ★ 2026-11-25 12:15 实机：诊断只喊不做（stuck() 每段只报一次，永远凑不齐
                #   "连续两次"）⇒ 报出后再等 60 秒仍没换状态，就**强制重置位置**。
                log.warning("卡住已持续 %.0fs 且 60 秒内无任何状态变化 ⇒ 强制重置位置（续档重进）",
                            machine.elapsed())
                machine.ack_escalation()
                stuck_hits = 0
                # ★ 2026-11-25 12:23：`process_re_enter()` 的返回值是 has_stage_changed()，
                #   重进到同一区域时为 False —— 不能因此跳过"重新计时"，否则下一 tick 立刻又报警。
                re_ok = False
                try:
                    re_ok = bool(self.process_re_enter())
                except Exception as exc:         # noqa: BLE001
                    log.warning("重进失败：%s: %s", type(exc).__name__, exc)
                finally:
                    log.info("重置位置结果：%r（无论成败都重新计时）", re_ok)
                    _receipt({"kind": "auto_reset", "stage": _stage_text()},
                             "process_re_enter", {"re_ok": re_ok},
                             "success" if re_ok else "exhausted")
                    if not re_ok:
                        # ⑤b：连自动重置都不生效 ⇒ 升级到人（否则就是整夜空转）
                        _notify_human("卡住且自动重置无效",
                                      f"阶段={_stage_text()!r}，已连续卡住超 60 秒且重置未生效")
                    self.current_stage = ""
                    last_key = None
                    machine.restart_clock()
                    machine.update(_fsm.Obs(world=_fsm.WORLD_UNKNOWN, action="重进后重置"))
        elif rec:
            stuck_hits = 0

        # ---- ④ 面板已处理 ⇒ 下一轮 ----
        if panel_name:
            time.sleep(1.0)
            continue

        # ---- ⑤ 看不到阶段行 ----
        if key is None:
            quiet += 1
            if quiet % 20 == 0:
                log.info("看不到阶段行（界面=%r，静默 %d 轮），继续等待", screen.current_screen(), quiet)
            # ★ G4-1（2026-12-16，作者裁定 A）：**阶段行缺失也要分发单步**。
            #   以前这里直接 continue ⇒ 无阶段行的界面（选择页/站点/面具/事件/面板）
            #   永远到不了 `_flow_step_once_raw` 的 kind 分支，被 ① 面板链抢先处理
            #   ⇒ 单步与连续跑不是同一套（G2 的委托在连续跑里白做）。
            #   flow 自己会 fail-closed（unknown ⇒ 不动作）；异常照旧记日志、sleep 2 秒再继续。
            _out_none = ""
            try:
                _out_none = flow_step_once(stage_text=text)
                log.info("连续跑·单步（无阶段行）：%s", _out_none)
                if "settle_report" in (_out_none or ""):
                    _settle_seen = True        # 本局结算页（settle_report）出现 ⇒ 本局结束
            except Exception as exc:             # noqa: BLE001
                log.warning("单步决策异常（无阶段行）：%s: %s", type(exc).__name__, exc)
            if _pf is not None:
                _pf["flow"] = round(time.perf_counter() - _pf["t0"], 3)
            # ★ 2026-12-31（优化③，作者）：unknown（切屏过渡帧、fail-closed 的一步）⇒ 只等 0.5 s 就重看
            #   （原来固定 2.0 s；过渡 1~2 s 就过去了）；其它无阶段行步骤照旧 2.0 s。
            time.sleep(0.5 if "界面=unknown" in (_out_none or "") else 2.0)
            continue

        # ---- ⑥ 阶段推进 ----
        cur, total, plane, station = key
        if key != last_key:
            self.current_stage = f"{cur}/{total}|第{plane}位面|{station}"
            self.stage_finish = False
            log.hr(f"当前阶段 {cur}/{total}，第{plane}位面，区域：{station}", 2)
            last_key = key
            quiet = 0

        # ---- ⑦ 分发（2026-12-01 作者要求：**连续跑复用单步决策链**）----
        # 唯一实现：每轮调 `flow_step_once()`（与单步调试同一个函数、同一张决策表），
        # 只在它明确"暂不处理 / fail-closed"时回退到旧大块处理器（过渡期，S2 删）。
        _step_out = ""
        _step_ok = False
        try:
            _step_out = flow_step_once(stage_text=text)
            _step_ok = bool(_step_out) and not any(
                k in _step_out for k in ("暂不处理", "fail-closed", "抓帧失败"))
            log.info("连续跑·单步：%s", _step_out)
            if "settle_report" in (_step_out or ""):
                _settle_seen = True            # 本局结算页（settle_report）出现 ⇒ 本局结束
        except Exception as exc:             # noqa: BLE001
            log.warning("单步决策异常（回退旧处理器）：%s: %s", type(exc).__name__, exc)
            _step_ok = False
        if _pf is not None:
            _pf["flow"] = round(time.perf_counter() - _pf["t0"], 3)
        if _step_ok:
            _decide("dispatch", station=station, handler="step_once", cur=cur, total=total)
            if getattr(self, "process_stage", False):
                log.info("本区域处理完成（process_stage=True）⇒ 交给单步继续走门")
            # 2026-12-02（作者裁定 A · 修正）：**C 服从 A**。
            #   原实现只看"去掉数字后的结论文本是否重复"，而"走近门"这件事的文本天然重复
            #   （每步都是"睁眼门已居中 ⇒ 走一步 W"），真正的进展恰好写在被抹掉的数字里
            #   （门宽 295→412→462→517→581）⇒ 实测走到第 8 步被误判卡住、强制重置。
            #   现在：**只有当"进展指纹也没变"时**才累加；指纹一变（门宽跨桶/门态变/事件数变/区域变）就清零。
            _sig_txt = re.sub(r"flow#\d+|\[\d+_\d+\.jpg\]|\d+(?:\.\d+)?", "#", _step_out or "")
            _now_sig = cache.get("progress_sig") or ""
            if _now_sig and _now_sig == _prev_progress_sig:
                if _sig_txt == _prev_step_sig:
                    _same_steps += 1
                else:
                    _prev_step_sig, _same_steps = _sig_txt, 1
            else:
                # 有进展（或首次）⇒ 不计"重复"
                _prev_step_sig, _same_steps = _sig_txt, 1
            _prev_progress_sig = _now_sig
            if _same_steps >= SAME_STEP_LIMIT:
                log.warning("连续 %d 步结论完全相同（%s…）⇒ 判定卡住，强制重置位置",
                            _same_steps, (_step_out or "")[:60])
                _same_steps = 0
                _prev_step_sig = ""
                try:
                    _re_ok2 = bool(self.process_re_enter())
                except Exception as exc:         # noqa: BLE001
                    log.warning("（连续同结论）重置失败：%s: %s", type(exc).__name__, exc)
                    _re_ok2 = False
                log.info("（连续同结论）重置结果：%r", _re_ok2)
                machine.restart_clock()
                last_key = None
            # ★ 2026-12-31 晚（按 2 局数据回退 ③）：只观察 0.4→2.5 s **无效** ——
            #   只观察次数/开怪成功 before 142/82=1.73 → after 20/12=1.67（几乎不变：狼尊战斗太快，
            #   每场只轮到 1~2 次只观察）⇒ 2.5 s 没换来步数减少，每局反而多等 ~20 s。回退 0.4。
            time.sleep(0.4)
            quiet += 1
            continue

        # ---- ⑦-old 回退：旧大块处理器（S2 验证通过后删除）----
        # ★ 2026-12-31（作者裁定 A，「忒修斯之船」）：**战斗区旧回退退役**——主循环不再调
        #   `_our_battle_stage`（battle_fallback）。事故 15:36~15:52（再跑 3 局的第 2 局）：
        #   flow 判 `unknown ⇒ fail-closed` 后回退旧处理器 → 它内部一整条链（战斗→走门→
        #   `_exit_door_strict`→旧面板链→重置→SEARCH→M7A→环视）**独占 15 分钟**，主循环回不到
        #   flow_step_once ⇒ 状态机（早就认识 station_select）没机会处理「选择下一站」页 ⇒ 死循环。
        #   规矩：旧链出问题就整段退役换状态机，不给旧链打补丁；没出问题的（event/finish）先留着。
        #   函数 `_our_battle_stage` 暂不删（只摘调用，可回退）。
        if any(k in station for k in ("首领", "战斗", "精英", "转化")):
            log.info("战斗区旧回退已退役 ⇒ 不调旧处理器，回状态机等下一轮（station=%s）", station)
        elif any(k in station for k in ("空白", "休整", "商店", "财富")):
            _decide("dispatch", station=station, handler="finish", cur=cur, total=total)
            self.process_battle_stage_finish()
        elif any(k in station for k in ("事件", "异常", "奖励", "铸造")):
            _decide("dispatch", station=station, handler="event", cur=cur, total=total)
            self.process_event_stage()
        else:
            # ★ 区域名读不准（OCR 抖动/被遮）⇒ 转 20° 复读一次再分发（M7A 的做法）
            st2 = _area_type_robust()
            if st2 and st2 != station and _is_known_area(st2):
                log.info("区域复读成功：%r → %r ⇒ 按新值分发", station, st2)
                station = st2
                if any(k in station for k in ("首领", "战斗", "精英", "转化")):
                    log.info("战斗区旧回退已退役（复读后=%s）⇒ 回状态机", station)
                elif any(k in station for k in ("空白", "休整", "商店", "财富")):
                    _decide("dispatch", station=station, handler="finish_reread",
                            cur=cur, total=total)
                    self.process_battle_stage_finish()
                elif any(k in station for k in ("事件", "异常", "奖励", "铸造")):
                    _decide("dispatch", station=station, handler="event_reread",
                            cur=cur, total=total)
                    self.process_event_stage()
                else:
                    log.info("复读后仍是不支持的类型：%s", station)
                    time.sleep(3.0)
            else:
                log.info("暂不支持的区域类型：%s（复读也没改善）", station)
                time.sleep(3.0)

        if getattr(self, "process_stage", False):
            log.info("本区域处理完成（process_stage=True）⇒ 走随意门")
            self.process_battle_stage_finish()

        time.sleep(1.0)
        quiet += 1

    log.warning("自研主循环达到时间上限 %.0f 分钟（最后阶段=%r）", max_minutes, last_key)
    return False


def run_divergent_universe(controller,
                           universe_type: Optional[str] = None,
                           *,
                           ensure_entry: bool = True) -> bool:
    """跑一局差分宇宙。

    :param controller: ``PcControllerBase`` 实例（``ctx.controller``）
    :param universe_type: ``"normal"`` / ``"cycle"``；None 表示按配置
    :param ensure_entry: 是否先由我们的入口流程导航到模式选择
    :return: 是否成功完成
    """
    summary = bridge.install_bridge(controller)
    log.info("桥接已安装：%s", summary)
    entry.install_entry_hook()

    import types
    ok = False
    try:
        if ensure_entry:
            if not entry.navigate_to_mode_select():
                log.error("入口导航失败，放弃本局")
                return False
        else:
            log.info("跳过入口导航（调用方保证已在差分宇宙界面）")

        du = DivergentUniverse()
        du.process_re_enter = types.MethodType(_our_re_enter, du)
        du.process_battle_stage = types.MethodType(_our_battle_stage, du)
        log.info("交给移植版 DivergentUniverse.start()，类型=%r", universe_type)
        ok = bool(du.start(universe_type=universe_type))
        log.info("移植版执行结束：%r", ok)
        return ok
    except Exception as exc:                    # noqa: BLE001 - 兜底并保留现场
        log.error("移植版执行异常：%s: %s", type(exc).__name__, exc)
        return False
    finally:
        backend = bridge.current_input()
        if backend is not None:
            try:
                backend.release_all_keys("run_divergent_universe 收尾")
            except Exception as exc:                   # noqa: BLE001
                log.debug('run_divergent_universe 忽略异常', exc)
        bridge.uninstall_bridge()
        try:
            entry.install_entry_hook(False)
        except Exception:                          # noqa: BLE001
            from sr_od.app.div_uni.m7a_compat import screen as _screen
            _screen.set_entry_hook(None)
        log.info("桥接已卸载（结果=%r）", ok)


def dry_run(controller, *, size: tuple[int, int] = (1920, 1080)) -> dict:
    """不启动游戏的自检：只验证桥接与界面判别链路是否通。"""
    from sr_od.app.div_uni.m7a_compat import screen

    summary = bridge.install_bridge(controller)
    result = {
        "bridge": summary,
        "frame_ok": False,
        "frame_size": None,
        "current_screen": None,
    }
    try:
        frame = controller.get_screenshot()
        result["frame_ok"] = frame is not None
        if frame is not None:
            result["frame_size"] = (frame.shape[1], frame.shape[0])
        result["current_screen"] = screen.current_screen()
    finally:
        bridge.uninstall_bridge()
    return result



# 事件框位置跟踪：**复用门那套 α-β 滤波**（作者 2026-11-30 裁定 A：统一用一个）
#   · 状态 x + v（v 在线学"转一点走多远"）
#   · 预测用**控制量 dx**（我们发的就是它），不用角度换算
#   · 丢框时 miss()，且 likely_centered() 能把"被角色挡住"当成"已居中"的证据
from sr_od.app.div_uni.m7a_port.door_tracker import TargetTracker as _TargetTracker
from sr_od.app.div_uni.m7a_port.door_tracker import same_fp as _same_fp

_EV_TRK = _TargetTracker()

#: flow 单步序号（作者要求：每条结论带序号+时间戳，避免读到旧日志行）
_FLOW_SEQ = 0

#: 上一次选中的画框指纹（宽, 高, 平均BGR）—— 用来发现"换了个目标"
_EV_ID_FP: tuple | None = None
_EV_SWITCH_VOTES = 0


def _box_fingerprint(frame, box):
    """画框指纹：宽高 + 框内平均颜色。同一目标转动时应基本不变。"""
    try:
        h, w = frame.shape[:2]
        sc = w / 1920.0
        x1, y1 = int(box[0][0] * sc), int(box[0][1] * sc)
        x2, y2 = int(box[1][0] * sc), int(box[1][1] * sc)
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return None
        crop = frame[y1:y2, x1:x2]
        mean = tuple(int(v) for v in crop.reshape(-1, 3).mean(axis=0))
        return (int(box[1][0] - box[0][0]), int(box[1][1] - box[0][1]), mean)
    except Exception:                                 # noqa: BLE001
        return None


def _fp_same(a, b) -> bool:
    """指纹是否同一个目标：宽高差 ≤20%，平均色差 ≤25。"""
    if not a or not b:
        return False
    wa, ha, ca = a
    wb, hb, cb = b
    if abs(wa - wb) > max(12, 0.2 * max(wa, wb)):
        return False
    if abs(ha - hb) > max(12, 0.2 * max(ha, hb)):
        return False
    return sum(abs(int(x) - int(y)) for x, y in zip(ca, cb)) / 3.0 <= 25.0



#: 在线标定：每 1px 需要多少 dx（初始值 0.05/285 —— 2026-11-30 实测 _turn_step 一步的位移）
_TURN_DX_PER_PX = 0.05 / 285.0
#: **转向限幅两段**（作者 2026-12-01：大角度放宽，精调保持细）
DX_MAX_BIG = 0.12        #: 大角度上限（≈450px/次）
DX_MAX_FINE = 0.06       #: 精调上限（≈225px/次）
DX_BIG_ERR_PX = 600      #: 超过这个误差就算"大角度"

_TURN_DX_SAMPLES = 0


def _dx_for_want(want_px: float) -> float:
    """把"希望特征移动多少像素"换成 `_turn_camera` 的 dx（**含方向与限幅**）。

    方向依据（2026-11-30 实测）：`dx>0` ⇒ 镜头左转 ⇒ **特征右移**；
    所以想让特征往左（want_px<0）就必须发 dx>0 ⇒ 结果是 `-want_px * 标定`。
    """
    dx = (-float(want_px)) * _TURN_DX_PER_PX
    # ★ 2026-12-01（作者要求"放宽"）：**大角度一次多转**。
    #   实测增益 0.000267 dx/px ⇒ 0.06 ≈ 225px。门常在 1000~1300px 外，
    #   原来永远撞 0.06 ⇒ 要转 5~6 次。改为**两段**：
    #     · 误差 ≥ 600px（大角度）⇒ 上限 DX_MAX_BIG（0.12 ≈ 450px/次）
    #     · 误差 <  600px（精调）  ⇒ 上限 DX_MAX_FINE（0.06 ≈ 225px/次），避免转过头
    _big = abs(float(want_px)) >= DX_BIG_ERR_PX
    _cap = DX_MAX_BIG if _big else DX_MAX_FINE
    return max(-_cap, min(_cap, dx))



#: 事件框合理性闸门（作者 2026-11-30 裁定 A）
EV_MIN_W = 100
EV_X_RANGE = (200, 1720)
EV_SWITCH_CONFIRM = 2


#: 抖动重捕：单次幅度（dx/px≈0.000267 ⇒ 0.010 ≈ 37px）与每个事件的预算
WIGGLE_DX = 0.020
WIGGLE_BUDGET = 2
_WIGGLE_USED: dict = {}          # 目标指纹 -> 已抖动次数（每个事件 ≤ WIGGLE_BUDGET）


def _wiggle_reacquire(getter, label: str = "event", key: str = ""):
    """**抖动重捕**（唯实现）：小幅转 → 反向转 → 回正，每步都检测一次。

    ★ 2026-11-30 作者定案：**只在"没有历史位置"时用**（有历史就交给 `TargetTracker` 预测，
      回头重抓是浪费时间）。场景：
        · 刚进事件区：标题牌≥1 但画框=0，且跟踪器没有位置
        · 退出事件面板回来，跟踪器已过期（调用方先 `clear()`）
      净转角为 0（-dx → +2dx → -dx），不会把已经对准的方向转歪。

    :param getter: 无参函数，返回候选框或 None（复用调用方的检测，不新写检测）
    :param key:    预算记账用的键（一般传目标指纹或 "session"）
    :return: (box | None, 说明文本)
    """
    used = _WIGGLE_USED.get(key, 0)
    if used >= WIGGLE_BUDGET:
        return None, f"抖动预算已用尽（{used}/{WIGGLE_BUDGET}）⇒ 不再抖动"
    _WIGGLE_USED[key] = used + 1

    from sr_od.app.div_uni.m7a_port import move_policy as _wig_mp

    plan = ((-WIGGLE_DX, 1), (+2 * WIGGLE_DX, 2), (-WIGGLE_DX, 3))
    for dx, step in plan:
        _turn_ctx("event_area_enter", _wig_mp.TURN_FINE, dx)
        time.sleep(0.55)
        box = getter()
        if box is not None:
            log.info("%s 抖动重捕：第 %d 下抓到（dx=%+.3f，本轮预算 %d/%d）",
                     label, step, dx, _WIGGLE_USED[key], WIGGLE_BUDGET)
            log.info(f"{label} 抖动重捕：第 {step} 下抓到 dx={dx:+.3f}")
            return box, f"抖动第 {step} 下抓到"
    log.info(f"{label} 抖动重捕：3 下都没抓到（本轮预算 {_WIGGLE_USED[key]}/{WIGGLE_BUDGET}）")
    return None, f"抖动 3 下仍无框（预算 {_WIGGLE_USED[key]}/{WIGGLE_BUDGET}）"


#: 标题牌（事件名字）的有效区域：事件名在画面上半部、水平居中一带。
#: 右侧 UI 的角色名会被 OCR 当成"白字标题"，必须靠这两条排除（实测 x=1749 那种）。
#: ★ 2026-12-01：改为**比例**（乘 REF_W/REF_H），不再写像素
TITLE_X_RANGE = (int(TITLE_X_RATIO[0] * REF_W), int(TITLE_X_RATIO[1] * REF_W))
TITLE_Y_MAX = int(TITLE_Y_MAX_RATIO * REF_H)


def _pick_title_plate(bgr=None):
    """在**标题牌候选**里挑一个可信的（作者 2026-11-30 裁定 B）。

    用途：画框被角色挡住、检不出来时，用标题牌 x 当**目标中心**
    （实测 标题牌 x=1021 / 框中心≈1020，误差 1px；数据见 docs/转向标定.md）。

    :return: (x, y) 或 None
    """
    try:
        rows = _find_event_titles(bgr=bgr)
    except Exception:                                  # noqa: BLE001
        return None
    # ★ 2026-12-02：`_find_event_titles` 已在出口换算成**参考空间(4K)**，
    #   这里直接用、不要再乘（之前这里乘了一次，是因为上游返回 1920；上游改了就必须同步）。
    ok = [(int(x), int(y)) for (x, y) in rows
          if TITLE_X_RANGE[0] <= int(x) <= TITLE_X_RANGE[1]
          and int(y) <= TITLE_Y_MAX]
    if not ok:
        return None
    return min(ok, key=lambda t: abs(t[0] - REF_CX))


def _pick_event_box(frame, boxes, fp_locked=None):
    """从候选框里挑出"同一个事件"的那个（作者 2026-11-30 裁定 A：目标要锁定）。

    规则（按优先级）：
      1. 有锁定指纹时，优先挑与它 `same_fp` 的框（可能有多个，取最靠中心的）；
      2. 都不与锁定指纹同源 ⇒ 视为"换目标"，取最靠中心的一个（并报告换了）；
      3. 没有锁定指纹 ⇒ 取最靠中心的一个。
    取"最靠中心"而不是 boxes[0]，是因为同一区域可能同时有 2 个事件框。
    2026-12-02（作者裁定 A）：**不再做 `_ev_plausible` 二次过滤** ——
    合法性只由 `event_yolo`（置信度 + `_geom_ok`）判一次；这里只负责"锁定同一个目标"。
    """
    boxes = [b for b in (boxes or [])]
    if not boxes:
        return None, None, "none"
    global _EV_SWITCH_VOTES
    def _cx(b):
        return (b[0][0] + b[1][0]) / 2.0
    if fp_locked is not None:
        same = [(b, _fp_same(fp_locked, _box_fingerprint(frame, b)))
                for b in boxes]
        same_ok = [b for (b, ok) in same if ok]
        if same_ok:
            _EV_SWITCH_VOTES = 0
            best = min(same_ok, key=lambda b: abs(_cx(b) - REF_CX))
            return best, _box_fingerprint(frame, best), "same"
        _EV_SWITCH_VOTES += 1
        best = min(boxes, key=lambda b: abs(_cx(b) - REF_CX))
        if _EV_SWITCH_VOTES < EV_SWITCH_CONFIRM:
            return None, None, "pending"
        return best, _box_fingerprint(frame, best), "switched"
    best = min(boxes, key=lambda b: abs(_cx(b) - REF_CX))
    return best, _box_fingerprint(frame, best), "new"


def flow_step_once(stage_text: str | None = None) -> str:
    """**自动化单步**（外层包装）：给结论加上序号与时间戳，便于按序号核对日志。

    :param stage_text: 主循环本步开头已读到的阶段行文本（`_our_loop` 传）→ 透传给
        `_flow_step_once_raw(stage_text=...)`；flow 里**动作之前**的只读判据复用它（不再重复 OCR）。
        None = 没传（`step.py` 单步 / 影子 等）→ 照旧现读。

    ★ 作者 2026-11-30 要求：日志里每条结论必须唯一可识别 ——
      之前用 `tail | grep` 读日志会读到上一条旧行，导致误判"cx 乱跳"。
    """
    global _FLOW_SEQ
    _FLOW_SEQ += 1
    stamp = time.strftime("%H:%M:%S")
    _obs_begin()                      # ★ P1：一条单步 = 一个观测快照（一帧一 OCR）
    # ★ 2026-11-30 作者要求：**每一步都存帧**，不用事后再采集。
    #   目录 debug/flow_frames/<session>/NNNN_<ts>.jpg + index.jsonl（一帧一条，含结论）
    _frame_path = ""
    try:
        _frm = _frame_grab()
        if _frm is not None:
            # ★ 2026-12-01（作者定 A）：改用 evidence 模块 —— 4K 环形 1 万帧 + JSONL 判据永久
            from sr_od.app.div_uni.m7a_port import evidence as _ev
            _rec = _ev.record(_frm, kind="flow", action="", result="",
                              extra={"flowSeq": _FLOW_SEQ, "stamp": stamp})
            _frame_path = str(_ev.FRAMES / _rec["day"] / _rec["frame"]) if _rec["frame"] else ""
            _EVIDENCE_REC = _rec
            # ★ 2026-12-21（作者：你接近没在监控）：每步把本帧 vs 上一帧的相似度交给 frame_watch（只观测）
            try:
                from sr_od.app.div_uni.m7a_port import frame_watch as _fw

                _fw.observe(_frm, _FLOW_SEQ)
            except Exception:                    # noqa: BLE001
                pass
    except Exception as _e:                          # noqa: BLE001
        _frame_path = ""
        _EVIDENCE_REC = None
    try:
        body = _flow_step_once_raw(stage_text=stage_text)
    except Exception as exc:                        # noqa: BLE001
        body = f"异常 {type(exc).__name__}: {exc}"
    finally:
        _obs_end()                    # ★ P1：一步结束，不再缓存
    out = f"flow#{_FLOW_SEQ} {stamp} {body}"
    if _frame_path:
        out += f"  [帧 {_frame_path.split(chr(92))[-1]}]"
    log.info("%s", out)
    # ★ 2026-12-01（作者定 A）：把**结论**补进同一天 JSONL（一帧一条 → 一条完整记录）
    try:
        if _EVIDENCE_REC is not None:
            from sr_od.app.div_uni.m7a_port import evidence as _ev
            _ev.annotate(_EVIDENCE_REC, result=body)
    except Exception:                                # noqa: BLE001
        pass
    return out


#: 「没门也没事件 ⇒ 小步搜索」的计数（键=阶段行文字），上限 4 步。
_SEARCH_COUNT: dict[str, int] = {}


#: **单步调试的唯一入口**（作者 2026-12-11 硬规矩）。
#: 单步调试只能调 `STEP_ENTRY()`：它内部走完整流程（含「战斗区优先开怪」等优先级），
#: 每次只做一个动作后返回。
#: ✗ 不许直接调 `_advance_stage_loop` / `_battle_step` / `ui_flow` 子步骤来代替单步 ——
#:   2026-12-10 我这样做过一次：跳过「战斗区先开怪」直接找门，在怪没清的区里空转 100+ 秒，
#:   作者看到的是「为什么在找门」，我讲的是「门没检出」，两边不在同一件事上。
#: 闸门：`tools/dev/githooks/pre-commit` 的 `single-step` 会扫 tools/dbg 下的直接调用。

#: ★ 2026-12-20（作者：「把「预期下一个节点」oracle 覆盖扩到主循环所有分支」）——
#:   每个界面分支动作发出后 `_note_action(界面)` 记下预期下一步（`ui_flow.MAIN_NEXT_ALLOW`）；
#:   下一步开头读到界面时对一次：`unknown` 算过渡（不清，等下一次），去了别的界面 ⇒ warning
#:   （**只记不改流程**，先跑一轮实机看会不会误报）。
_LAST_ACTION_EXPECT: list = []


def _note_action(kind: str) -> None:
    """主循环某分支动作已发出 ⇒ 记「预期下一个节点」允许集（查 ui_flow.MAIN_NEXT_ALLOW）。"""
    try:
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_o

        _allow = _UF_o.MAIN_NEXT_ALLOW.get(kind)
    except Exception:                              # noqa: BLE001
        return
    if _allow:
        _LAST_ACTION_EXPECT[:] = [(kind, tuple(_allow))]


def _oracle_step_check(kind: str) -> None:
    """跨步 oracle：上一步分支动作后的预期节点 vs 本次读到的界面（unknown 过渡不算）。"""
    if not _LAST_ACTION_EXPECT:
        return
    if kind == "unknown":
        return
    _src, _allow = _LAST_ACTION_EXPECT[0]
    _LAST_ACTION_EXPECT.clear()
    if kind not in _allow:
        log.warning("[动作后验] 主循环 %s：动作后没到预期节点：预期=%s 实际=%s", _src, _allow, kind)


def _flow_step_once_raw(dry: bool = False, stage_text: str | None = None) -> str:
    """**自动化单步**：判界面 → 自己选一个动作 → 只做这一个 → 返回结论。

    :param dry: True = **影子模式**（作者 2026-12-13 C1a）：照常判界面/选动作，
        但所有输入（键盘/鼠标/点击，含 `auto` 包装层）都被吞掉并记录 ⇒
        用来和旧主循环 `div_uni_auto.run()` 做决策对照，不碰游戏。
    :param stage_text: 本步开头主循环已读到的阶段行文本。**只给动作之前的只读判据复用**
        （`_stage_key(stage_text)`）——动作前没发过输入 ⇒ 画面没变 ⇒ 与现读等价；
        **动作之后**的读取（`_press_f_series` 按 F 后等阶段变化、`_battle_step()` 之后的
        `_stage_key()`）仍走无参现读（发过输入画面就变了，不能复用）。
        None = 没传（单步/影子/旧调用方）→ 全部照旧现读。
    """
    if dry:
        from sr_od.app.div_uni.m7a_port.shadow import shadow_input

        with shadow_input() as _sh:
            _out = _flow_step_once_raw(dry=False, stage_text=stage_text)
            log.info("[影子] 决策=%r｜%s", _out, _sh.summary())
            return _out
    from sr_od.app.div_uni.m7a_port import move_policy as _mv   # 局部导入，避免依赖模块别名

    frame = _frame_grab()
    if frame is None:
        return "抓帧失败：没拿到画面"
    kind = _screen_kind(frame)
    _oracle_step_check(kind)
    _decide("step", phase="flow_observe", ui=kind)

    titles = []
    boxes = []
    try:
        from sr_od.app.div_uni.m7a_port import event_templates as _ET
        boxes = _ET.find_event_boxes(frame, kind=kind)
    except Exception:                              # noqa: BLE001
        boxes = []
    try:
        # ★ 2026-12-20（作者裁定 A）：先算画框再找标题牌（画框锚定；没框回退旧行为）
        titles = _find_event_titles(bgr=frame, boxes=boxes)
    except Exception:                              # noqa: BLE001
        titles = []

    # ★ 2026-12-14（作者裁决 A）：结算报告页 ⇒ 点「返回主界面」收尾（唯一实现 ui_flow）。
    # ★ 2026-12-14（作者裁决 A）：大厅（du_home）顺手读**本周积分**并记日志。
    #   作者原话：「这个标志是可以点的，点了会跳到领取每周奖励」⇒ 只观测，不自动点。
    if kind in ("du_home", "du_mode_select"):
        try:
            from sr_od.app.div_uni.m7a_port import weekly_score as _WS

            _txt_ws = _WS.log_once()
            # ★ 2026-12-14（作者裁决 A → 实现）：积分已满时**顺手领掉每周奖励**。
            #   真机链路：点左下角标志 → 积分奖励页 → 一键领取 → 关弹窗 → 关面板。
            #   作者原话：「这个标志是可以点的，点了会跳到领取每周奖励」。
            #   开关 AUTO_CLAIM_WEEKLY=0 可关掉；每进程只试一次（避免反复点）。
            if (_ws_claim_tried[0] is False and _WS.is_weekly_capped()
                    and os.environ.get("AUTO_CLAIM_WEEKLY", "1") != "0"):
                _ws_claim_tried[0] = True
                from sr_od.app.div_uni.m7a_port import weekly_claim as _WC

                _ok_ws, _why_ws = _WC.claim_weekly_rewards()
                if _ok_ws:
                    log.info("每周积分奖励：%s", _why_ws)
                else:
                    log.warning("每周积分奖励未完成：%s", _why_ws)
                return "大厅 ⇒ %s（%s）" % (_txt_ws, _why_ws)
        except Exception as exc:                     # noqa: BLE001
            log.debug("大厅积分/领奖处理失败：%s", exc)

    # ★ 2026-12-17（run25 19:51 实机，作者：确认是状态机问题就改状态机）：
    #   `docs/状态机.md` 的状态表里 du_home / du_mode_select **早就写明了出边**：
    #     du_home →「继续进度」→ du_confirm ／「开始游戏」→ du_mode_select
    #     du_mode_select →「继续进度」→ du_confirm
    #   （`ui_flow.EXIT` / `ui_flow.classify` / `tests/sim/fake_game.py` 也都有）
    #   但主循环这个 dispatcher 之前**只实现了领奖**：du_home 其余情况掉到「单步暂不处理」，
    #   du_mode_select 根本没有分支 ⇒ 重置/入口落在这两页时主循环原地空转（10 分钟）。
    #   补的是**状态表的出边**（动作复用 `_click_reset_button`，crop 用实测坐标）。
    if kind == "du_mode_select":
        if _click_reset_button("继续进度", RESET_CROP_RESUME):
            _note_action("du_mode_select")
            return "模式选择（du_mode_select）⇒ 点「继续进度」（状态表：→ du_confirm）"
        # ★ 2026-12-21：**模式选择页本身没有「继续进度」**（要先点「周期演算」卡 → 详情页才有）——
        #   run42 08:44 卡在这里空转（每轮 WARNING 找不到继续进度）。改走既有入口链：
        #   `entry.navigate_to_mode_select()` 自己会点卡 → 继续进度 / 开始挑战（唯一实现，不要另写）。
        try:
            from sr_od.app.div_uni.m7a_port import entry as _E_ms

            if _E_ms.navigate_to_mode_select():
                _note_action("du_mode_select")
                return "模式选择（du_mode_select）⇒ 走入口链 navigate_to_mode_select（结果=True）"
        except Exception as exc:                 # noqa: BLE001
            log.warning("模式选择入口链失败：%s: %s", type(exc).__name__, exc)
        return "模式选择（du_mode_select）⇒ 没点到「继续进度」且入口链失败（状态表：等待）"
    if kind == "du_detail":
        # ★ 2026-12-30（作者：已知界面补进状态机）：差分宇宙详情页（周期演算/常规演算）
        #   ⇒ 点「启动「差分宇宙」」/「进入星阶模式」（复用 ui_flow 的 challenge 动作，不新写点击）
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_dt

        ok_dt = bool(_UF_dt._act(("text", "challenge")))
        if ok_dt:
            _note_action("du_detail")
        return "界面=du_detail（差分宇宙详情页）⇒ 点「启动/进入星阶模式」（结果=%r）" % (ok_dt,)
    if kind == "talent_recruit":
        # ★ 2026-12-31（作者）：人才管理阶段·招聘阶段 ⇒ 读 3 张区域卡 → 站点优先级挑 → 点卡 → 确认
        _ok_tl, _why_tl = _handle_talent_recruit()
        if _ok_tl:
            _note_action("talent_recruit")
        return (f"界面=talent_recruit（人才管理·招聘阶段）⇒ {_why_tl}"
                f"（成功={_ok_tl}，现在界面={_screen_kind()}）")
    if kind == "du_home":
        if _click_reset_button("继续进度", RESET_CROP_START):
            _note_action("du_home")
            return "大厅（du_home）⇒ 点「继续进度」（状态表：→ du_confirm）"
        if _click_reset_button("开始游戏", RESET_CROP_START):
            _note_action("du_home")
            return "大厅（du_home）⇒ 点「开始游戏」（状态表：→ du_mode_select）"
        return "大厅（du_home）⇒ 没点到「继续进度 / 开始游戏」（状态表：等待）"
    # ★ 2026-12-14：「敌方信息」面板 ⇒ 直接关掉（复用 `_close_enemy_info`）。
    #   它是按 Z / 点怪弹出的详情页，不是战斗；阶段行被它遮住时不许当"进战"。
    if kind == "enemy_info":
        ok = _close_enemy_info()
        if ok:
            _note_action("enemy_info")
        return "界面=enemy_info（敌方信息面板）⇒ 关闭（结果=%r）" % (ok,)

    # ★ 2026-12-14：敌方信息面板 ⇒ ESC 关掉（唯一实现 `_close_enemy_info`）。
    if kind == "enemy_info":
        ok = _close_enemy_info()
        if ok:
            _note_action("enemy_info")
        return "界面=敌方信息面板 ⇒ 关掉（结果=%r）" % (bool(ok),)

    if kind == "settle_report":
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_R

        ok = _UF_R._act(("text", "return_main"))      # noqa: SLF001
        if ok:
            _note_action("settle_report")
        return "界面=settle_report ⇒ 点「返回主界面」（结果=%r）" % (ok,)

    if kind == "adventure_exit":
        # ★ 2026-12-15（作者定案）：**冒险区等未支持区域 ⇒ 退出并结算**（单步也走）。
        #   唯一实现 = ui_flow 的 EXIT 表 `adventure_exit` → ("settle_exit",)；
        #   灰度 `SETTLE_ON_ADVENTURE`：0=停手 / 1=只记日志 / 2=真结算。
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_R
        ok = _UF_R._act(("settle_exit",))          # noqa: SLF001
        if ok:
            _note_action("adventure_exit")
        return "界面=adventure_exit ⇒ 退出并结算（结果=%r）" % (ok,)

    if kind == "pause":
        if not _wait_pause_panel_ready(3.0):
            return "界面=pause ⇒ 暂停面板还在淡入（未就绪）⇒ 本轮不点「暂离」"
        ok = _click_reset_button("暂离", (0.60, 0.78, 0.24, 0.10))
        if ok:
            _note_action("pause")
        return f"界面=pause ⇒ {'点了「暂离」' if ok else '没点到「暂离」（等你确认）'}"
    if kind == "du_confirm":
        ok = _click_reset_button("确认", (0.0, 0.0, 1.0, 1.0),
                                 exact=False, max_len=4, exclude=("取消",))
        if ok:
            _note_action("du_confirm")
        return f"界面=du_confirm ⇒ {'点了「确认」' if ok else '没点到「确认」'}"
    if kind == "reward_panel":
        _send_click_norm(0.944, 0.312)
        _note_action("reward_panel")
        return "界面=reward_panel ⇒ 点了右上角 X"
    if kind == "unknown":
        return "界面=unknown ⇒ **不动作**（fail-closed）"
    if kind == "station_select":
        # ★ 2026-12-01（作者定稿）：选下一站 —— 按唯一优先级表挑卡 + 点确定
        _ok2, _why2 = _handle_station_select()
        if _ok2:
            _note_action("station_select")
        return f"界面=station_select ⇒ {_why2}（成功={_ok2}，现在界面={_screen_kind()}）"
    if kind == "mask":
        # ★ 2026-12-15（作者）：欢愉假面 · 选择一张面具（开局面具页）
        #   → 交给 `ui_flow` 的唯一实现 pick_mask（照 M7A：读名字→第一个；读不到→中间兜底）
        from sr_od.app.div_uni.m7a_port import ui_flow as _UF_mk
        _ok_mk = False
        try:
            _ok_mk = bool(_UF_mk._act(("pick_mask",)))
        except Exception as _e_mk2:            # noqa: BLE001
            log.warning("选面具异常：%s: %s", type(_e_mk2).__name__, _e_mk2)
        if _ok_mk:
            _note_action("mask")
        return (f"界面=mask（欢愉假面·选择一张面具）⇒ 选面具 结果={_ok_mk}，"
                f"现在界面={_screen_kind()}")
    if kind == "choice_detail":
        # ★ 2026-12-22（run52）：选择页的「拥有祝福 / 拥有方程」详情浮层 ⇒ 点「收起」回选择页
        try:
            _ok_cd = bool(_close_choice_detail())
        except Exception as _e_cd:            # noqa: BLE001
            log.warning("选择页详情浮层收起异常：%s: %s", type(_e_cd).__name__, _e_cd)
            _ok_cd = False
        if _ok_cd:
            _note_action("choice_detail")
        return (f"界面=choice_detail（选择页·拥有祝福/方程 详情浮层）⇒ 点「收起」结果={_ok_cd}，"
                f"现在界面={_screen_kind()}")
    if kind == "choice_page":
        # ★ 2026-12-01（作者裁定 A）：**复用**既有 `_handle_choice_page()`
        #   （选择页标题→按黄标优先级选卡→点确认→验证消失），不新写选卡逻辑。
        _ok = _handle_choice_page()
        if _ok:
            _note_action("choice_page")
        return (f"界面=choice_page ⇒ _handle_choice_page 结果={_ok}，"
                f"现在界面={_screen_kind()}")
    if kind == "reward_popup":
        # ★ 2026-12-01（作者裁定 A）：奖励弹窗**只做一件事** —— 点空白处关闭。
        #   原来它跟 event_panel 混在一个分支调 _handle_event_ui ⇒ 结果 False 且界面还是 unknown。
        _send_click_norm(0.50, 0.90)
        _note_action("reward_popup")
        return f"界面=reward_popup ⇒ 点空白处关闭（现在界面={_screen_kind()}）"
    if kind == "event_story":
        # ★ 2026-12-31（作者裁定 A）：事件页拆状态 —— 剧情文本页只**推进一步**（定位按钮 选择/继续 或点 ▼），
        #   不再让 `_event_options_right()` 把正文短句当选项点 10 次（16:13 冒牌眷属 BLOCKED ~100s）。
        _ok = _event_story_step()
        if _ok:
            _note_action("event_story")
        return (f"界面=event_story（剧情文本页）⇒ 翻页 结果={_ok}，"
                f"现在界面={_screen_kind()}")
    if kind == "event_options":
        # ★ 2026-12-31（作者裁定 A）：选项页 ⇒ 复用既有 `_event_option_pick`（随机选一项 + 验证 + 确定）
        _ok_o, _why_o = _event_option_pick()
        if _ok_o:
            _note_action("event_options")
        return (f"界面=event_options ⇒ 选项确认 结果={_ok_o}（{_why_o}），"
                f"现在界面={_screen_kind()}")
    # ★ 2026-12-17（run20 实机 16:18）：主循环落在**局外**（重置中途退出后停在 world_entrance）
    #   以前这里只回「单步暂不处理」⇒ 16:18→16:19 每 13s 一步、空转到时间上限。
    #   现在复用既有入口链回局内：
    #     · world_entrance/main/guide/phone_menu/supply_popup/item_desc ⇒ entry.navigate_to_mode_select
    #       （run19 实测从 main 走到 in_run 78s；与 ensure_ready 同一条入口链）
    #     · login/kicked（被顶下线/登录页）⇒ ensure_in_run 恢复链（ensure_ready 同款用法）
    if kind in ("login", "kicked"):
        log.info("界面=%s（局外：被顶下线/登录页）⇒ 走恢复链 ensure_in_run()", kind)
        try:
            _ok_rec, _det_rec = ensure_in_run(max_rounds=3, timeout=120.0)
        except Exception as exc:            # noqa: BLE001
            _ok_rec, _det_rec = False, f"异常 {type(exc).__name__}: {exc}"
        if _ok_rec:
            _note_action(kind)
        return (f"界面={kind}（局外）⇒ 恢复链 ensure_in_run 结果={_ok_rec} detail={_det_rec}，"
                f"现在界面={_screen_kind()}")
    if kind in ("world_entrance", "main", "guide", "phone_menu", "supply_popup", "item_desc"):
        from sr_od.app.div_uni.m7a_port import entry as _entry_mod
        log.info("界面=%s（局外）⇒ 走入口链 navigate_to_mode_select 回局内", kind)
        _ok_ent = False
        try:
            _ok_ent = bool(_entry_mod.navigate_to_mode_select(timeout=180.0, enter_run=True))
        except Exception as exc:            # noqa: BLE001
            log.warning("回局内入口链异常：%s: %s", type(exc).__name__, exc)
        if _ok_ent:
            _note_action(kind)
        return (f"界面={kind}（局外）⇒ entry 入口链回局内 结果={_ok_ent}，"
                f"现在界面={_screen_kind()}")
    if kind != "in_run":
        return f"界面={kind} ⇒ 单步暂不处理（只记录）"

    # ★ 2026-11-30（作者要求）：**F 提示优先** —— 只要读到白名单标签，就只做"按 F"这一个动作。
    #   复用既有三件套：`_prompt_label()`（读标签）/ `_should_press_f()`（白名单判据）/
    #   `_press_f_series()`（按 F + 验证）。不新写任何实现。
    try:
        _lab = _prompt_label() or ""
    except Exception:                                  # noqa: BLE001
        _lab = ""
    if _lab and _should_press_f(_lab):
        _ok = _press_f_series(None, label_hint=_lab)
        return (f"F 提示={_lab!r}（白名单内）⇒ **按 F** 结果={_ok}"
                f"（标题牌={len(titles)}）")
    # ★ 2026-12-01（作者裁定 A）：**非白名单提示不再中止本步**。
    #   实测：靠近随意门时 OCR 会把画面里的装饰点读成 '••••'（F 其实还没出现），
    #   旧逻辑"非空即 return" ⇒ 这一步既不按 F 也不靠近，白跑一步。
    #   作者说明：像「造物调试台」这类本来就不需要互动 ⇒ 走过去即可，不必停。
    _lab_note = ""
    if _lab:
        _lab_note = f"F 提示={_lab!r} 不在白名单（不按，继续接近）"

    # 区域准入（作者 2026-12-01）：只有 事件/奖励/遭遇 区域才把画框/标题牌当"有未完成事件"；
    # 读不到区域类型时**不拦**（保持旧行为），免得因为 OCR 抖动反而漏掉真事件。
    _area_now = ""
    try:
        _k_area = _stage_key(stage_text)
        _area_now = _k_area[3] if _k_area else ""
    except Exception:                                  # noqa: BLE001
        _area_now = ""
    _area_is_event = (not _area_now) or any(k in _area_now for k in EVENT_AREA_TYPES)
    _has_event_now = _area_is_event and (bool(boxes) or bool(titles))
    try:
        # ★ 2026-12-01（作者拍板）：改用**带记忆的滞回判定**（防遮挡/单帧误判）
        _door_state, _door_box, _door_rule = _door_state_stable(
            frame, kind=kind, stage=_area_now,
            prompt_whitelist=bool(_lab and _should_press_f(_lab)),
            roi=_door_roi_hint(stage_text))
        log.info(f"flow 门态：state={_door_state} rule={_door_rule}")
    except Exception as _e_dl:                        # noqa: BLE001
        log.debug("门锁状态判定失败：%s", _e_dl)
        _door_state, _door_box, _door_rule = None, None, "error"
    # ★ 2026-12-22（作者裁 C）：记「刚见过睁眼门」——下一步漏检时 `_battle_step` / 盲走分支**不盲走**（原地重判）
    if _door_state == "open":
        _mark_door_seen_open(stage_text, box=_door_box)

    # ★ 2026-12-01（作者裁定 A）：**一次算好"过滤后的画框数"**，战斗分支与决策表共用，
    #   避免同一概念在两个分支里取不同口径（实测被 1 个假候选挡住开怪）。
    # ★ 2026-12-01（作者裁定 A · 修正）：**区域准入要算在战斗分支之前**。
    #   实测 23:34：战斗区里 `find_event_boxes` 返回 1 个均值(34,34,34) 的暗框，
    #   于是"有事件"成立 ⇒ 战斗分支被 `not _ev_boxes_ok` 挡掉 ⇒ 落到"小步搜索"，永不找怪。
    #   正确语义：非 事件/奖励/遭遇 区**一律把画框当 0**（作者早已定过这条规则）。
    _area_now_bt = ""
    try:
        _kk = _stage_key(stage_text)
        _area_now_bt = (_kk[3] if _kk else "") or ""
    except Exception:                              # noqa: BLE001
        _area_now_bt = ""
    _area_ok_event_bt = bool(_area_now_bt) and any(
        k in _area_now_bt for k in EVENT_AREA_TYPES) or (not _area_now_bt)
    try:
        # ★ 2026-12-21（性能）：复用本步开头算好的 `boxes`（原来这里又跑一遍 YOLO，+0.41s/步）
        _ev_boxes_ok = len(boxes or []) if _area_ok_event_bt else 0
    except Exception:                              # noqa: BLE001
        _ev_boxes_ok = len(boxes or []) if _area_ok_event_bt else 0

    # ★★ 2026-12-01（作者裁定 B）：**战斗区优先开怪**（`_area_needs_engage_first` 的
    #   顺序守卫 `_order_guard_blocks_walk()` 本来就是这个意思，但 flow 之前没调它）。
    #   战斗中 ⇒ 只报告；未进战 ⇒ 走一轮 `_battle_step()`。
    try:
        # ★ 2026-12-23（优化 #1-E）：刚见过睁眼门（同区、≤2 步）⇒ 既有规则「门已睁眼 ⇒ 本区已清完」
        #   ⇒ 没有怪 ⇒ 不可能在战斗 ⇒ 不调 `_in_battle_now()`（省 HUD 裁片 OCR 0.72 s/走门步）。
        #   其它步骤照旧查；`_in_battle_now()` 本身不改。
        if not _door_seen_recently(stage_text) and _in_battle_now():
            try:
                _ensure_battle_toggles("战斗中")      # ★ 2026-12-21：战斗中确保自动/二倍速开
            except Exception as exc:               # noqa: BLE001
                log.debug("确保战斗开关忽略异常：%s", exc)
            return "战斗中 ⇒ 本轮只观察（等战斗结束）"
        # ★ 2026-12-01（作者裁定 A）：阶段行**读不到**时，用画面特征兜底判"是否战斗区"：
        #   顶部有 BOSS 名牌（"等级xx"）或 `_see_enemy()` 命中 ⇒ 也算战斗区。
        #   这样"阶段行刚好读空"不会让开怪分支失效（实测首领区就是这样漏掉的）。
        _engage_area = _area_needs_engage_first(stage_text)
        # 记忆「最近一次解析到的区域类型」：阶段行**短暂读空**时用它兜底。
        # 实测 22:53 那一步就是这样漏掉战斗分支的：`_area_needs_engage_first()` 因
        # `_stage_key()` 读到 None 返回 False，而画面特征兜底只认 BOSS 名牌
        # （普通「战斗」区没有"等级xx"字样）=> 落到"小步搜索"，本该开怪。
        global _LAST_BATTLE_AREA
        try:
            _area_key_bt = _current_area_key(stage_text)
        except Exception:                      # noqa: BLE001
            _area_key_bt = ""
        _k_area_now = _stage_key(stage_text)
        if _k_area_now is not None:
            _LAST_BATTLE_AREA = any(t in (_k_area_now[3] or "") for t in BATTLE_AREA_TYPES)
        if not _engage_area:
            _engage_area = bool(_LAST_BATTLE_AREA)
        if not _engage_area:
            try:
                _rows_bt = _ocr_frame_norm(frame)
                _boss_line = any(("等级" in (t or "")) or ("示死祸源" in (t or ""))
                                 for (t, _x, _y) in _rows_bt)
                _engage_area = bool(_boss_line or _see_enemy_fast())
            except Exception:                      # noqa: BLE001
                _engage_area = False
        # ★ 2026-12-01（作者裁定 C·A 部分）：**门已睁眼 ⇒ 本区已清完**，跳过开怪。
        #   实测：BOSS 打死后门 open，战斗分支仍调 `_battle_step()` ⇒ 白走 3 秒找不存在的怪。
        # 门态已在上面统一算过（全 flow 只算一次），这里直接复用
        # 2026-12-01（作者裁定 A）：**口径必须统一** —— 战斗分支看"过滤后的画框数"，
        # 与决策表同一口径。原来这里用原始候选 `boxes`，1 个假候选就把开怪整个挡掉
        # （实测 22:55：乙行画框=1、决策表事件=0，flow 落到"小步搜索"，与预演不一致）。
        # 本区已判定"无敌人" ⇒ 战斗分支**让位**，落到决策表去找门/搜索（作者裁定）。
        # ★ 2026-12-15：**看见敌人就撤销「本区无敌人」**（否则一次误判会粘到整局/跨进程）
        if _engage_area:
            try:
                _boss_now = any(("等级" in (t or "")) or ("示死祸源" in (t or ""))
                                for (t, _x, _y) in _ocr_frame_norm(frame))
                if _boss_now or _see_enemy_fast():
                    _revoke_no_target(_area_key_bt)
            except Exception:                      # noqa: BLE001
                pass
        if _engage_area and _area_key_bt in _ENGAGE_NO_TARGET_AREAS:
            _engage_area = False
        if _engage_area and not _ev_boxes_ok and _door_state != "open":
            _b = _battle_step(door_now=_door_state)   # ★ 2026-12-31（优化②）：复用本步已算的门态
            # ★ 2026-12-11（连续跑 09:54 实录）：`_battle_step` 可能在内部重新判门，
            #   发现门已睁眼就返回「交给走门分支」—— 那是**交接说明，不是动作**。
            #   原来把它直接当结论返回，连续跑会 8 步同一句 ⇒ 判卡住 ⇒ 强制重置。
            #   现在：这类交接结论**不返回**，当轮继续落到下面的门决策表真正执行。
            if "交给走门分支" not in _b:
                _k_bt = _stage_key()
                _area_bt = (_k_bt[3] if _k_bt else "") or "?"
                return f"战斗区（{_area_bt}）⇒ {_b}"
            log.info("战斗区：门已睁眼（内部重判）⇒ 本轮不返回，直接进入走门决策")
    except Exception as _e_bt:                          # noqa: BLE001
        # ★★ 2026-12-14（闸门 ㉙）：**不许静默降级**。
        #   事故：`_ENGAGE_TRIED_AREAS |= ...` 让 `_battle_step()` 抛 UnboundLocalError，
        #   这里只 log.warning 就往下走 ⇒ 战斗分支整段失效，真机表现是「首领区不开怪、只会盲走」，
        #   而 30 道闸全绿。现在：异常必须变成**可见的具名失败**，不再落到下一个分支。
        log.warning("战斗分支异常：%s: %s", type(_e_bt).__name__, _e_bt)
        return (f"BLOCKED_BATTLE_STEP_EXC：战斗分支异常 {type(_e_bt).__name__}: {_e_bt}"
                " （不降级到其它分支，请查日志/补测试）")

    # ★★ 2026-12-01（作者裁定 A）：**区域决策表** —— 一步只做一个动作，自上而下命中即执行
    #   1) 睁眼门 + 无事件   ⇒ 走向门
    #   1b) 睁眼门 + 有事件  ⇒ 走向事件（★ 2026-12-30 优化 14，作者选 A：**事件优先于门**）
    #      现场（14:00:53~14:01:24，10/13 铸造区）：门偶发判成 open（宽=149）⇒ 决策表第 1 条抢走事件目标
    #      ⇒ 转头看门 4 次才回到事件。事件是确定目标（画框锁定、连续居中），做完画框消失 `_has_event_now`=False 才走门。
    #   2) 闭眼门 + 有事件    ⇒ 走向事件（落到下面的既有事件分支）
    #   3) 闭眼门 + 无事件    ⇒ 重置位置（**每区只 1 次**，作者定案）
    #   4) 没有门 + 有事件    ⇒ 走向事件（落到既有事件分支）
    #   5) 没有门 + 无事件    ⇒ 小步搜索（≤4 步，见文件末尾兜底）

    if _door_state == "open" and _door_box and not _has_event_now:
        # ★ 2026-12-11（A5，作者裁决）：**F 标签=「随意门」⇒ 一定已到门边，直接按**。
        #   证据① M7A 参考实现：F 出现时门宽仅 153~262px（本文件 L6447 原注释）；
        #        而我们实测走到 910px 还在「走一步」⇒ 每区多耗约 40 秒。
        #   证据② 09:47:54 实机：F 提示='随意门' ⇒ 按 F 成功过区。
        #   证据③ 全库 OCR 核对（366 帧）：有「随意门」的 6 帧 **全部读对，0 例残字**。
        #   只认「随意门」（_is_random_door_label）：事件/战利品/结束/退出 都有 F，但标签不同，不会误按。
        _lab_f = ""
        try:
            # ★ 2026-12-23（优化 #1-B）：本步开头已读过 `_lab`（同一帧、无输入）⇒ 直接复用，
            #   不再调第二次 `_prompt_label()`（那会再付 0.14~0.6 s；且它内部本来就先试 _prompt_label_ours）
            _lab_f = _lab
        except Exception as exc:                 # noqa: BLE001
            log.debug("走门分支读 F 标签失败：%s", exc)
        if _lab_f and _is_random_door_label(_lab_f):
            _w_f = int(abs(_door_box[1][0] - _door_box[0][0]))
            log.info("F 标签『%s』⇒ 已到门边（门宽 %dpx）⇒ 直接按 F", _lab_f, _w_f)
            if _press_f_series(None, label_hint=_lab_f):
                return f"F 标签『{_lab_f}』⇒ 已到门边（宽={_w_f}px）⇒ 直接进门"
            log.warning("按 F 未生效（标签『%s』）⇒ 退回居中/走一步逻辑", _lab_f)
        _dx1, _dy1 = _door_box[0]
        _dx2, _dy2 = _door_box[1]
        _cx_d = int((_dx1 + _dx2) / 2)
        _ref_assert_cx(_cx_d, "睁眼门")      # ★ 参考空间断言（防 4K/1920 混用）
        _err_d = _cx_d - REF_CX
        _dead_d = int(REF_DEAD_RATIO * REF_W)
        _w_d = int(abs(_dx2 - _dx1))
        if abs(_err_d) <= _dead_d:
            # ★ 2026-12-31（作者 A）：**走不动兜底** —— 门宽连续 2 步没变（被宝箱/造物挡住）
            #   ⇒ 左右交替侧移 0.45s 绕开（同盲走分支那套），不再原地 W 到卡住 129s → 强制重置。
            #   实机 12:51:58~12:53:06 财富区 8/13：睁眼门宽 294 不变 ×10 步、F 提示='贵重战利品'。
            _st_d = _DOOR_WALK_STALL
            if _st_d.get("key") != _area_now or _st_d.get("w") is None:
                _st_d.clear()
                _st_d.update({"key": _area_now, "w": _w_d, "n": 0, "flip": 0})
            elif abs(_w_d - _st_d["w"]) <= 4:
                _st_d["n"] = int(_st_d.get("n", 0)) + 1
            else:
                _st_d["w"] = _w_d
                _st_d["n"] = 0
            if _st_d["n"] >= 2:
                _sdir = "d" if (int(_st_d.get("flip", 0)) % 2 == 0) else "a"
                _st_d["flip"] = int(_st_d.get("flip", 0)) + 1
                _st_d["n"] = 0
                _moved_s = False
                try:
                    _moved_s = _strafe_checked(_sdir, 0.45)
                except Exception as exc:              # noqa: BLE001
                    log.debug("走门被挡侧移失败：%s", exc)
                log.info("走门被挡：门宽 %d 连续 2 步没变（F 提示=%r）⇒ 侧移 %s 0.45s 绕开（移动=%s）",
                         _w_d, _lab, _sdir, _moved_s)
                return (f"**睁眼门**被挡（宽={_w_d} 连续没变）⇒ 侧移 {_sdir} 0.45s 绕开"
                        f"（移动={_moved_s}）｜F 提示={_lab!r}")
            # ★ 2026-12-13（作者裁决 A）：**按门宽分级前进**（远走大步、近走小步）。
            #   实测 22:11 休整区(12/13)：固定 0.5s 时门宽每步只 +20~30px（210→294 用了 6 步，
            #   每步 20 秒 ⇒ 进一个区要 5 分钟）。门宽是可靠的距离信号，用它定步长：
            #     宽 <300px（远）⇒ 1.0s ≈2 米；<500px ⇒ 0.7s；≥500px（近）⇒ 0.5s 保持稳。
            _step_s = _door_step_s(_w_d)
            _door_walk_step(_step_s, _w_d)
            return (f"**睁眼门**已居中 cx={_cx_d} 宽={_w_d} ⇒ 走一步 W {_step_s:.2f}s"
                    f"（按门宽分级：远大步/近小步）"
                    + (f"｜{_lab_note}" if _lab_note else ""))
        _dx_d = _dx_for_want(-_err_d)
        _turn_ctx("door_in_view_center", _mv.TURN_FINE, _dx_d)
        return (f"**睁眼门** cx={_cx_d} 宽={_w_d} err={_err_d:+d}px "
                f"⇒ 自适应转向 dx={_dx_d:+.4f}（走向门）"
                + (f"｜{_lab_note}" if _lab_note else ""))

    if _door_state == "open" and not _door_box:
        # ★ 2026-12-21（作者裁 A）：门判 open 但**没有框**（近/斜角：眼睛模板与粉体框都失手，
        #   靠 `_door_lock_state` 第三判据「提示带读到随意门」判的）。先按 F（用提示带/`_prompt_label`
        #   读到的标签）；读不到就**不动**（别落进「没门+无事件 ⇒ 小步搜索」把镜头/人带走）。
        _lab_o = ""
        try:
            _lab_o = _lab
        except Exception as exc:                 # noqa: BLE001
            log.debug("门 open 无框：读 F 标签失败：%s", exc)
        if not _lab_o:
            try:
                for _row in (_ocr_crop_rows(frame, PROMPT_BAND_CROP) or []):
                    _t = _row[0] if _row else ""
                    if _t and _is_random_door_label(str(_t)):
                        _lab_o = str(_t)
                        break
            except Exception as exc:             # noqa: BLE001
                log.debug("门 open 无框：读提示带失败：%s", exc)
        if _lab_o and _should_press_f(_lab_o):
            if _press_f_series(None, label_hint=_lab_o):
                return f"门 open 无框（提示带「随意门」）⇒ F 提示={_lab_o!r} ⇒ 按 F 成功"
        return "门 open 无框（提示带「随意门」）⇒ 本轮不动（等下一帧按 F）"

    # ★ 2026-12-13（作者裁决 A）：`unknown`（被角色/角度遮住，rule=occluded）**也走盲走分支**。
    #   实测 20:27 财富区：门态 unknown ⇒ 落到"小步搜索"（只转向不前进）⇒ 宝箱永远碰不到。
    #   宝箱不需要精确门态：F 提示出现就按（M7A 同样糊：它连门态都不判，直接走+查 F）。
    if _door_state in ("closed", "unknown") and not _has_event_now:
        # ★★ 2026-12-13（作者裁决）：**先盲走找 F 提示**，别一上来就判异常态。
        #   实测 20:15 财富区(11/13)：门闭眼、无事件框 ⇒ 旧逻辑本轮不动手、直接交
        #   `_search_two_rounds()`；可宝箱就在前面，只是 `_enumerate_events()` 只认
        #   浮空标题牌 ⇒ 看不见宝箱 ⇒ 白扫两圈。
        #   M7A（process_battle_stage_finish L786-883）也不认宝箱本体：先走 + 查 F。
        _lab_bw = ""
        try:
            _lab_bw = _lab
        except Exception as exc:                 # noqa: BLE001
            log.debug("盲走分支读 F 标签失败：%s", exc)
        # ★ 2026-12-30（作者裁 B）：**不识别宝箱** —— 盲走分支只认「随意门」F 提示（战利品等不按）
        if _lab_bw and _is_random_door_label(_lab_bw):
            if _press_f_series(None, label_hint=_lab_bw):
                return f"**门态={_door_state} + 无事件** 但 F 提示={_lab_bw!r}（白名单内）⇒ 按 F 成功"
            log.warning("盲走分支按 F 未生效（标签=%r）⇒ 本步改走一步", _lab_bw)
        # ★★ 2026-12-13（作者口述）：**读到了 F 提示但不在白名单** ⇒ 不是我们要的东西
        #   （可能是售货机/造物台/装饰），保持视角**向右平移**一段绕开，然后去找门。
        if _lab_bw and not _is_random_door_label(_lab_bw):
            _moved = False
            try:
                _moved = _strafe_checked("d", 0.8)
            except Exception as exc:          # noqa: BLE001
                log.debug("盲走分支右移失败：%s", exc)
            return (f"**门态={_door_state} + 无事件**，F 提示={_lab_bw!r}（非门提示：宝箱等 ⇒ 不按）"
                    f" ⇒ 保持视角向右平移 0.8s（移动={_moved}）后交给找门")
        # ★ 2026-12-22（作者裁 A+C 的 C）：刚见过睁眼门（≤2 步）⇒ 本轮**不盲走**（原地重判门态）。
        #   防其它漏检场景下「门态 unknown ⇒ 盲走 0.5s 离门 ⇒ 8 步同结论 ⇒ 强制重置」。
        if _door_seen_recently(stage_text):
            return (f"**门态={_door_state}** 但刚见过睁眼门（≤{_DOOR_SEEN_OPEN_HOLD} 步内门态=open）"
                    " ⇒ 本轮不盲走，交回主循环原地重判门态（漏检兜底，非『本区无门』）")
        _key_bw = _current_area_key(stage_text) or ""
        # ★ 落盘读（单步跨进程有效；内存字典只当缓存，与磁盘合并取大值）
        _disk_bw = _load_blind_walk()
        _n_bw = max(int(_BLIND_WALK_COUNT.get(_key_bw, 0)), int(_disk_bw.get(_key_bw, 0)))
        try:
            # 复用 `_stage_key()`（唯一阶段行解析）：它第 4 段就是区域类型
            _sk_bw = _stage_key(stage_text)
            _kind_bw = (_sk_bw[3] if _sk_bw else "") or ""
        except Exception:                      # noqa: BLE001
            _kind_bw = ""
        _budget_bw = _BLIND_WALK_MAX_WEALTH if "财富" in _kind_bw else _BLIND_WALK_MAX
        if _key_bw and _n_bw < _budget_bw:
            _BLIND_WALK_COUNT[_key_bw] = _n_bw + 1
            _disk_bw[_key_bw] = _n_bw + 1
            _save_blind_walk(_disk_bw)
            # ★ 2026-12-20（作者提议）：盲走也按门宽分级（有框才分；没框 0.5s 旧默认）
            _w_bw = int(abs(_door_box[1][0] - _door_box[0][0])) if _door_box else 0
            _step_bw = _door_step_s(_w_bw) if _w_bw > 0 else 0.5
            # ★ 2026-12-30（作者裁 B）：**不识别宝箱、直接绕路找门** —— 门被宝箱挡住时门检测判 no_body
            #   （实测 20:02 财富区帧 8483_200237.jpg：_door_lock_state=(None,None), no_body），
            #   旧「盲走」直行不转向 12 步到不了门 ⇒ BLOCKED 死循环。改成 直走 + 左右交替偏一点（绕路），
            #   只认「随意门」F 提示（宝箱的 战利品/贵重战利品 不按，见上）。
            try:
                _strafe_checked("a" if (_n_bw % 2 == 0) else "d", 0.35)
            except Exception as exc:             # noqa: BLE001
                log.debug("绕路找门侧移失败：%s", exc)
            _door_walk_step(_step_bw, _w_bw)
            # ★★ 2026-12-13（作者口述设计）：走完之后**用同一帧顺手再查一次**：
            #   ① F 提示（宝箱就在跟前时省一轮）；② **门是否已进入视野且睁眼**。
            #   查门**不额外操作、不转视角** —— 只是看当前画面，所以不影响盲走节奏。
            #   作者原话：「过程中也可以一直调用不额外操作、不转视角的找门（等门被动出现
            #   在视野里），如果找到睁眼的门就去门，找不到就继续正常走盲走流程。」
            _lab2 = ""
            try:
                _lab2 = _prompt_label() or _prompt_label_ours() or ""
            except Exception as exc:             # noqa: BLE001
                log.debug("盲走后读 F 标签失败：%s", exc)
            if _lab2 and _is_random_door_label(_lab2):
                if _press_f_series(None, label_hint=_lab2):
                    _BLIND_WALK_COUNT[_key_bw] = 0
                    _disk_bw[_key_bw] = 0
                    _save_blind_walk(_disk_bw)
                    return (f"**门态={_door_state} + 无事件** ⇒ 盲走第 {_n_bw + 1}/{_budget_bw} 步后"
                            f" F 提示={_lab2!r}（白名单内）⇒ 立刻按 F 成功")
            _open2, _box2 = None, None
            try:
                # ★ 2026-12-13（作者裁决 A）：**复用刚抓的帧**做轻量复查。
                #   原来 `_door_lock_state()` 内部又 `_frame_grab()` + 跑 YOLO ⇒ 每步多 ~10 秒
                #   （实测 34~51 秒/步）。这里传帧进去，只走眼-瞳模板这一条便宜路径。
                _f2 = _frame_grab()
                if _f2 is not None:
                    _open2, _box2 = _door_lock_state(bgr=_f2)
            except Exception as exc:             # noqa: BLE001
                log.debug("盲走后查门失败：%s", exc)
            # ★ 2026-12-18：`_door_lock_state` 返回的是 "open"/"closed"/None —— **"closed" 也 truthy**；
            #   原来写 `if _open2 and …` 把闭眼门当成了"门已进入视野且睁眼"（run39 20:45:07）。
            if _open2 == "open" and _box2 and _door_width(_box2) >= 120:
                # ★ 2026-12-13：**必须真有框且有宽度**才算"门已出现"。
                #   旧写法只看 `_open2`：招牌被误判时 box=None ⇒ 宽=0 也算发现门 ⇒ 计数被清零。
                #   真门实测最小 329px（远距），120px 是安全带。
                _BLIND_WALK_COUNT[_key_bw] = 0
                _disk_bw[_key_bw] = 0
                _save_blind_walk(_disk_bw)
                # ★ 2026-12-13：`_door_width(box)` 直接收 box；
                #   之前写成 `_door_width({"box": _box2})` ⇒ 内部异常被吞 ⇒ 永远显示「宽=0px」。
                _w2 = _door_width(_box2) if _box2 else 0
                return (f"**门已进入视野且睁眼**（宽={_w2}px）⇒ 下一步走门"
                        f"（盲走第 {_n_bw + 1}/{_budget_bw} 步后被动发现，未额外转向）")
            return (f"**门态={_door_state} + 无事件** ⇒ 盲走第 {_n_bw + 1}/{_budget_bw} 步（门宽 {_w_bw} ⇒ W {_step_bw:.2f}s）"
                    f"（顺手查门=未出现｜F 标签={_lab_bw!r}")
        # ★ 2026-12-17（实机 cont_run14 10:03~10:13）：以前这里只 `return` 一句话「交给既有
        #   `_search_two_rounds()`」——而它是 `_exit_door_strict` 的**内嵌函数**，主循环里没人调它
        #   ⇒ 每步 13 秒空转（盲走 6 步→同一句话→再盲走…）。现在**真的**交回 I7 统一过门链：
        #   判门 → SEARCH 2 圈 → FINE 居中 → 走近 → F → 面板链 → 验阶段 → 重置 1 次 → 仍无 ⇒ BLOCKED。
        try:
            _res_bw = _exit_door_strict(allow_search=True)
        except Exception as exc:             # noqa: BLE001
            log.warning("盲走预算用完 ⇒ I7 过门链异常 %s: %s", type(exc).__name__, exc)
            _res_bw = "BLOCKED"
        log.info("盲走 %d 步仍无 F 提示 ⇒ I7 过门链终态 = %s", _n_bw, _res_bw)
        return (f"**门态={_door_state} + 无事件** ⇒ 盲走 {_n_bw} 步仍无 F 提示（异常态）"
                f" ⇒ I7 过门链终态={_res_bw}")

    # ★ 2026-12-01（作者裁定 A）：**战斗/首领/商店/休整区不会有事件**。
    #   实测：战斗区里冒出一个均值(34,34,34)的暗框被当事件，err=-1501px 把镜头猛拽过去。
    #   作者早已定过「只有 事件/奖励/遭遇 三区有事件」，但决策表没查这条 —— 现在补上。
    if boxes and not _ev_boxes_ok:
        log.info("画框 %d 个但区域=%r 不是事件区 ⇒ 不当作事件（防暗色假框）",
                 len(boxes), _area_now)
        boxes = []

    # in_run：事件优先（**画框丢失时用卡尔曼预测位置**，作者 2026-11-30 要求）
    # ★ 2026-11-30（作者裁定 A）：**先按合理性闸门过滤**，再进分支。
    #   否则"只剩假框"时 boxes 非空 ⇒ 走"都不可信 ⇒ 不动作"，永远到不了抖动重捕。
    # 2026-12-02（作者裁定 A）：**不再有第二道判据**。
    #   旧的 `_ev_plausible`（“高≥1.5×宽”）是紫色壳时代的经验，会把 YOLO 认出的
    #   油画事件（473x561，比例 1.19）否掉。合法性现在**只由 event_yolo 一处负责**
    #   （置信度 + `_geom_ok`）。这里直接使用检测结果。
    _boxes_raw = boxes
    if boxes:
        global _EV_ID_FP
        box, fp, why = _pick_event_box(frame, boxes, _EV_ID_FP)
        if why == "pending":
            return "候选都与锁定目标不同源（待确认 {}/{}）⇒ 本轮不动作".format(_EV_SWITCH_VOTES, EV_SWITCH_CONFIRM)
        if box is None:
            # ★ 2026-11-30：所有候选都被合理性闸门滤掉 ⇒ 本轮不动作（原来这里直接 TypeError 崩溃）
            return (f"候选 {len(boxes)} 个但都不可信（宽/位置/颜色不过闸）⇒ 本轮不动作"
                    f"（标题牌={len(titles)}）")
        cx = int((box[0][0] + box[1][0]) / 2)
        fp_txt = f"id=w{fp[0]}xh{fp[1]} 均值{fp[2]} 选={why}" if fp else "id=?"
        if why == "switched":
            log.info("换目标：旧 id=w%dxh%d 均值%s → 新 %s ⇒ 跟踪器清零",
                     _EV_ID_FP[0], _EV_ID_FP[1], _EV_ID_FP[2], fp_txt)
            _EV_TRK.clear()
        if fp is not None:
            _EV_ID_FP = fp
        raw_cx = cx                                   # ★ 现测值（日志/结论报它）
        _EV_TRK.update(cx, 0.0)
        cx = int(round(_EV_TRK.x if _EV_TRK.x is not None else cx))
        _ref_assert_cx(cx, "事件框")
        err = cx - REF_CX
        dead = int(REF_DEAD_RATIO * REF_W)
        if abs(err) <= dead:
            went = False
            try:
                _send_key_raw("w", up=False)
                import time as _t2
                _t2.sleep(0.5)
                _send_key_raw("w", up=True)
                went = True
            except Exception:                      # noqa: BLE001
                pass
            return (f"事件已居中(cx={cx}, |err|={abs(err)}≤{dead}) ⇒ "
                    f"{'走一步 W 0.5s' if went else '走近失败'}")
        dx_step = _dx_for_want(-err)
        _allowed = _mv.turn_allowed("event_area_enter", _mv.TURN_FINE)
        _turn_ok = _turn_ctx("event_area_enter", _mv.TURN_FINE, dx_step)
        log.info(f"flow 转向：policy允许={_allowed} turn_ok={_turn_ok} dx={dx_step:+.4f}")
        _EV_TRK.predict(dx_step)
        return (f"事件 raw_cx={raw_cx} tracker={cx} {fp_txt} err={err:+d}px "
                f"⇒ **自适应转向 dx={dx_step:+.4f}**"
                f"（标题牌={len(titles)} 画框={len(_boxes_raw)}→{len(boxes)}）")
    # ★ 作者 2026-11-30 裁定 A：**现测优先** —— 画框检不到时，先每步重读标题牌；
    #   只有标题牌也读不到，才退到跟踪器预测（再不行才抖动重捕）。
    # ★ 2026-12-01（作者）：**商店等区域不会有事件** —— 只有 事件/奖励/遭遇 三区有。
    #   读不到区域类型时不拦（保持旧行为，防 OCR 抖动误杀）。
    # ★ 2026-12-01（作者裁定 A）：标题牌兜底**必须确认**是事件区。
    #   `_area_is_event` 在"区域读不到"时是 True（当初为了防 OCR 抖动误杀事件框），
    #   但那对**兜底动作**是危险的：实测首领区阶段行读空那一刻，标题牌拿世界标签
    #   （复活装置/造物调试台之类）当目标，抢在战斗分支前面走了一步 W。
    _area_confirmed_event = bool(_area_now) and any(k in _area_now for k in EVENT_AREA_TYPES)
    if not boxes and titles and _door_box is None and _area_confirmed_event:
        # ★ 2026-12-01（作者裁定 A）：**门优先于标题牌** —— 只要找到门体（哪怕状态 unknown），
        #   就不用标题牌兜底。实测：门 open 但记忆被 TTL 清空时，标题牌假阳性把镜头转走。
        _tp = _pick_title_plate(frame)
        if _tp is not None:
            _cx_t = int(_tp[0])
            _err_t = _cx_t - REF_CX
            _dead_t = int(REF_DEAD_RATIO * REF_W)
            if abs(_err_t) <= _dead_t:
                _send_key_raw("w", up=False)
                import time as _t5
                _t5.sleep(0.5)
                _send_key_raw("w", up=True)
                _EV_TRK.update(_cx_t, 0.0)
                return (f"画框=0 但标题牌 x={_cx_t} 已居中（|err|={abs(_err_t)}≤{_dead_t}）"
                        f"⇒ 走一步 W 0.5s（src=title）")
            _dx_t2 = _dx_for_want(-_err_t)
            log.info(f"flow 转向(标题牌)：dx={_dx_t2:+.4f} err={_err_t:+d}")
            _turn_ctx("event_area_enter", _mv.TURN_FINE, _dx_t2)
            _EV_TRK.update(_cx_t, 0.0)
            return (f"画框=0 ⇒ **用标题牌 x={_cx_t} 当目标**（err={_err_t:+d}px）"
                    f"⇒ 自适应转向 dx={_dx_t2:+.4f}（src=title）")

    if titles or _EV_TRK.x is not None:
        if _EV_TRK.x is None:
            # ★ 2026-12-01（作者要求去重）：这里**不再**做标题牌兜底 ——
            #   标题牌兜底只保留第一份（带 `_door_box is None` + 确认事件区 两个闸门）。
            #   本块只负责：无历史位置时的**抖动重捕**（找画框，不碰标题牌）。
            # 作者 2026-11-30 定案：无历史位置时用**抖动重捕**（净回正），
            # 不再"单向转一小步"（那是净偏移，会越转越歪）。
            from sr_od.app.div_uni.m7a_port import event_templates as _et3
            _key = f"{_EV_ID_FP}" if _EV_ID_FP is not None else "session"
            _box, _note = _wiggle_reacquire(lambda: (_et3.find_event_boxes(_frame_grab()) or [None])[0],
                                            label="event", key=_key)
            if _box is not None:
                _cx = int((_box[0][0] + _box[1][0]) / 2)
                _EV_TRK.update(_cx, 0.0)
                return (f"有标题牌{[(int(x), int(y)) for x, y in titles]}但画框=0"
                        f"（无历史位置）⇒ {_note} cx={_cx}（标题牌=1）")
            return (f"有标题牌{[(int(x), int(y)) for x, y in titles]}但画框=0"
                    f"（无历史位置）⇒ {_note} ⇒ 本轮不动作")
        pred = _EV_TRK.miss()
        if pred is not None:
            # ★ 卡尔曼：画框被角色挡住时，用预测位置继续决策（不判"没目标"）
            cx_p = int(round(pred))
            # 2026-12-02：改成参考空间常量（原来硬编码 960 / 0.015*1920，
            # 而 cx_p 是 4K 坐标 ⇒ err 恒偏 +960 ⇒ 丢框后一直同一方向补偿）
            err = cx_p - REF_CX
            dead = int(REF_DEAD_RATIO * REF_W)
            if abs(err) <= dead:
                _send_key_raw("w", up=False)
                import time as _t3
                _t3.sleep(0.5)
                _send_key_raw("w", up=True)
                return (f"画框=0 ⇒ 跟踪预测 cx={cx_p} 已居中 ⇒ 走一步 W 0.5s"
                        f"（miss={_EV_TRK.misses}）")
            # 用**控制量 dx**预测（不是角度）：dx>0 ⇒ 镜头左转 ⇒ 特征右移
            dx_p = _dx_for_want(-err)
            _allowed2 = _mv.turn_allowed("event_area_enter", _mv.TURN_FINE)
            _turn_ok2 = _turn_ctx("event_area_enter", _mv.TURN_FINE, dx_p)
            log.info(f"flow 转向(丢框)：policy允许={_allowed2} turn_ok={_turn_ok2} dx={dx_p:+.4f}")
            _EV_TRK.predict(dx_p)
            return (f"画框=0 ⇒ 跟踪预测 cx={cx_p} err={err:+d}px ⇒ "
                    f"**自适应转向 dx={dx_p:+.4f}**（标题牌={len(titles)} miss={_EV_TRK.misses}）")
        return (f"画框连续 {_EV_TRK.misses} 次没测到 ⇒ 放弃预测，下一步应转向搜索（本次不动）")

    door = None
    try:
        door = _find_door_by_templates()
    except Exception:                              # noqa: BLE001
        door = None
    if door and door[0]:
        return "没有事件、检出**门** ⇒ 下一步应走近门（本次不动，等你点头）"
    # 决策表第 5 条：没有门、也没有事件 ⇒ **小步转向搜索**（预算 4 步）
    _SEARCH_DX = 0.012
    _search_key = (_stage_text() or "unknown")
    # ★ 2026-12-13：计数**落盘**（单步跨进程有效）；只保留当前区域键，换区自动清零。
    _counts_all = _load_probe_budget()
    _counts = {_search_key: _counts_all.get(_search_key, 0)}
    _n = _counts[_search_key]
    if _n < 4:
        _counts[_search_key] = _n + 1
        _save_probe_budget(_counts)
        _turn_ctx("event_area_enter", _mv.TURN_FINE, _SEARCH_DX)
        return f"事件=0 门=0 ⇒ 小步搜索第 {_n + 1}/4 步（dx={_SEARCH_DX:+.4f}）"
    # 2026-12-01（作者要求）：搜索预算用完仍没找到门/事件 => 明确报错，不许静默等人工。
    # 作者原话：「如果搜索结束后没有看到门睁眼，那就报错吧」。
    return (f"**报错 BLOCKED_NO_DOOR_AFTER_SEARCH**：本区（{_search_key}）"
            f"搜索 {_n} 步后仍无门/事件、门也未睁眼 ⇒ 需要人工介入（状态={_door_state!r}）")


STEP_ENTRY = _flow_step_once_raw    #: 单步调试唯一入口（tools/dbg/step.py 只调它）
