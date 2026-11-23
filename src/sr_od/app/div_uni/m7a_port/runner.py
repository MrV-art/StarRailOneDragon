# -*- coding: utf-8 -*-
"""一次性跑通「移植版差分宇宙」的胶水层。

职责只有串联，不含业务逻辑：

    1. 把 compat 层接到 OneDragon 控制器（帧 + 输入）
    2. 注册入口钩子，并由我们自己的流程把界面推到「模式选择」
    3. 交给移植来的 DivergentUniverse 跑完一局
    4. 收尾：释放所有按键 + 断开桥接（异常路径也要走到）

为什么收尾要释放按键
--------------------
本机踩过的坑：脚本在 ``keyDown('w')`` 里被强杀 ⇒ 配对的 keyUp 永不执行 ⇒
游戏层面 W 一直按着，角色自己一直往前走。所以这里用 ``try/finally`` 保证
无论成功、失败还是异常，都会调用一次 ``release_all_keys``。
"""

from __future__ import annotations

import time
from typing import Optional

from sr_od.app.div_uni.m7a_compat import log
from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
from sr_od.app.div_uni.m7a_port import entry
from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse


def ensure_ready(controller, *, enter_run: bool = True, retries: int = 2) -> bool:
    """把游戏送到"已进局且稳定"的状态（入口 + 重试 + 稳定性确认）。

    ★ 2026-11-23 实机：手工一段段跑脚本太容易状态错位（主世界/加载中/暂停面板），
      所以把"就绪"这一步固化：宁可多花 60 秒确认，也别在错的地方启动 loop
      （loop 在错地方会静默空转、看起来像"卡住"）。
    """
    from sr_od.app.div_uni.m7a_compat import screen

    # ① 等窗口
    for _ in range(30):
        if controller.is_game_window_ready:
            break
        log.info("等待游戏窗口…")
        time.sleep(2)
    if not controller.is_game_window_ready:
        log.error("游戏窗口一直没就绪")
        return False

    # ② 已在局内就免了
    if screen.is_in_run():
        log.info("已在局内，跳过入口")
        return True

    for attempt in range(1, retries + 2):
        log.info("入口尝试 %d/%d（enter_run=%r）", attempt, retries + 1, enter_run)
        try:
            entry.navigate_to_mode_select(timeout=300, enter_run=enter_run)
        except Exception as exc:                      # noqa: BLE001
            log.warning("入口异常：%s: %s", type(exc).__name__, exc)

        # ③ 确认局内连续 N 次为真（加载瞬间会出现"假局内"）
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


def _our_re_enter(self, timeout: float = 120.0) -> bool:
    """替换移植代码的 ``process_re_enter``：用我们**已验证**的入口来续档。

    为什么替换（★ 实机两轮）：
      M7A 版是 暂离 → 等主世界 → 按 F 进大厅 → ``change_to(mode_select)`` → **自己**点继续进度。
      它假设「F 一定站在终端旁」，而我们常常是从区域里直接暂离的（不在终端旁），
      于是 F 那步被跳过 → change_to 把界面带进局内 → 它再点「继续进度」就点空 ⇒
      ``RuntimeError: 未找到继续进度按钮``。
      我们的入口（指南→旷宇纷争→差分宇宙→前往参与→开始游戏→周期演算→继续进度）实测 27~59 秒稳定可用，
      所以这里直接用我们自己的，把「继续进度」也交给我们的 ``_click_text``。
    """
    from sr_od.app.div_uni.m7a_compat import screen      # noqa: PLC0415 - 局部导入避免循环

    log.info("重新进入关卡（使用我们的入口实现）")
    started = time.monotonic()

    # ① 回到"有继续进度"的那一屏
    ok = entry.resume_to_mode_select(timeout=timeout)
    if not ok:
        log.info("轻量返回失败，改用完整入口（不自动续档）")
        ok = entry.navigate_to_mode_select(timeout=min(240.0, timeout), enter_run=False)
    if not ok:
        # ★ 21:39 实机：点模式卡有时会**直接续档进局**（界面=divergent_in_run），
        #   此时 _seen("continue") 当然为假，但其实已经达成目的（回到局内）。
        if screen.is_in_run():
            log.info("已在局内 ⇒ 视为重进成功")
            return True
        log.error("两种方式都没能回到续档屏")
        return False

    # ② 自己点继续进度
    if not entry._click_text("continue", timeout=min(20.0, timeout)):
        log.error("没找到「继续进度」按钮")
        return False

    # ③ 等阶段推进（复用移植代码里的等待逻辑，它已处理跨周确认框）
    if not self.wait_stage_after_continue():
        raise RuntimeError("重新进入关卡失败")
    log.info("重新进入关卡完成，用时 %.0fs", time.monotonic() - started)
    return self.has_stage_changed()


ENEMY_TEMPLATE = "./assets/images/screen/divergent_universe/enemy.png"
STAGE_TEMPLATE = "./assets/images/screen/divergent_universe/stage.png"
ENEMY_CROP = (675 / 1920, 41 / 1080, 274 / 1920, 37 / 1080)     # (x,y,w,h) 顶部敌人名牌
STAGE_CROP = (33 / 1920, 52 / 1080, 68 / 1920, 60 / 1080)       # 左上角阶段图标
F_CROP = (998 / 1920, 473 / 1080, 40 / 1920, 30 / 1080)


def _see_enemy() -> bool:
    from sr_od.app.div_uni.m7a_compat import auto
    return auto.find_element(ENEMY_TEMPLATE, "image", 0.9, crop=ENEMY_CROP) is not None


def _walk(seconds: float, sprint: bool = True, stop_on_enemy: bool = True) -> bool:
    """按住 W 前进；期间若看到敌人名牌就提前返回 True。"""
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


def _turn_camera(dx_ratio: float = 0.14, duration: float = 0.35) -> None:
    """用左键拖拽转动镜头。

    ★ 2026-11-23 21:20 实机验证：``auto.drag_mouse`` 归一化坐标左键拖拽能转视角
      （画面差 20+），且**转完前方两只敌人后顶部名牌立刻出现**。
      dx_ratio 是相对屏幕宽度的拖动量（0.14 ≈ 270px，约 20~30°）。
    """
    from sr_od.app.div_uni.m7a_compat import auto
    x0, y0 = 0.5, 0.5
    auto.drag_mouse((x0, y0), (x0 + dx_ratio, y0), duration=duration)
    time.sleep(0.25)


def _scan_enemy_by_turning(max_steps: int = 18, dx_ratio: float = 0.14) -> bool:
    """原地转一圈找敌人名牌；找到返回 True（镜头已对准敌人方向）。

    为什么这样可行（★ 实机 21:20）：敌人名牌只在**敌人处于前方视野**时出现，
    所以"名牌在不在"本身就等于"敌人是否在这个朝向"。M7A 进区时正好一直朝前走，
    自然能遇到；我们的移植版在门边被卡住时就永远看不到 → 死循环。
    """
    from sr_od.app.div_uni.m7a_compat import log
    if _see_enemy():
        return True
    for i in range(max_steps):
        _turn_camera(dx_ratio)
        if _see_enemy():
            log.info("转身 %d 步后看到敌人名牌（约 %d°）", i + 1, (i + 1) * 20)
            return True
    return False


def _approach_and_attack(self, max_steps: int = 10) -> bool:
    """朝已对准的方向**边走边打**；进入战斗返回 True。

    ★ 为什么要边走边打（实机 21:23）：原来"先走 6 秒再连点 6 下"容易**走过头**——
      走过去时敌人已经在身后，点空。人打的时候是一路点一路走，命中率高得多。
      游戏里点击画面中心 = 朝该方向攻击并突进，所以这里每步：点一次 → 前压 1.5 秒。
    """
    from sr_od.app.div_uni.m7a_compat import auto, log
    for step in range(1, max_steps + 1):
        auto.mouse_click(960, 540)          # 朝正前方攻击（带位移）
        time.sleep(0.35)
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
            log.info("阶段图标消失 ⇒ 已进入战斗（边走边打第 %d 步）", step)
            return True
        _walk(1.5, sprint=False, stop_on_enemy=False)
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
            log.info("阶段图标消失 ⇒ 已进入战斗（第 %d 步前压后）", step)
            return True
    return False


def _wait_battle_end(self, max_seconds: float = 420.0) -> None:
    """等这场战斗结束（阶段图标重新出现）。战斗中游戏自动打，这里只处理弹窗。"""
    from sr_od.app.div_uni.m7a_compat import auto, log
    from sr_od.app.div_uni.m7a_compat import screen as _screen

    started = time.monotonic()
    while time.monotonic() - started < max_seconds:
        if self.end_loop or self.stage_finish:
            return
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is not None:
            log.info("战斗结束（阶段图标已恢复，用时 %.0fs）", time.monotonic() - started)
            return
        # 战斗结算/奖励弹窗
        if self.check_click_close() or self.check_title():
            time.sleep(1.5)
            continue
        if self.check_auto_battle():
            time.sleep(1.5)
            continue
        time.sleep(2.0)
    log.warning("等待战斗结束超时 %.0fs", max_seconds)


def _stage_text() -> str:
    """读左上角阶段行并**归一化**，读不到返回空串。

    ★ 21:43 实机踩到假阳性：同一阶段 OCR 时而读出全角「（1/20）」、时而半角「(1/20)」，
      直接比字符串会被当成"阶段已推进"，于是战斗区提前收工 ⇒ 主循环又静默空转。
      所以这里统一：全角括号→半角、去掉「•」等前缀装饰、压缩空白。
    """
    import re as _re
    from sr_od.app.div_uni.m7a_compat import auto, screen
    txt = auto.get_single_line_text(crop=screen.IN_RUN_LINE_CROP, max_retries=1) or ""
    txt = (txt.replace("（", "(").replace("）", ")")
              .replace("－", "-").replace("—", "-").replace("－", "-"))
    txt = _re.sub(r"^[^0-9(]*", "", txt)          # 去掉 "• "、空格等前缀
    txt = _re.sub(r"\s+", "", txt)                # 压缩空白
    return txt if ("/" in txt or "位面" in txt) else ""


_STAGE_RE = None


def _stage_key():
    """把阶段行解析成 (序号, 总数, 位面, 区域) 元组；解析不出（含残读）返回 None。

    ★ 22:03 实机踩到：进入门的过渡帧 OCR 只读到 '(1/13)第'，与完整串不同 ⇒
      误判"阶段已推进"，于是战斗流程提前收工、主循环又静默空转。
      现在只认**能完整解析**的阶段串，残读一律视为"没变化"。
    """
    global _STAGE_RE
    import re as _re
    if _STAGE_RE is None:
        _STAGE_RE = _re.compile(r"^\((\d+)/(\d+)\)第([一二三])位面(?:-(.+))?$")
    txt = _stage_text()
    if not txt:
        return None
    m = _STAGE_RE.match(txt)
    if not m:
        return None
    cur, total, plane, station = m.groups()
    return (cur, total, plane, (station or "").strip())


def _walk_into_door(self, before_stage: str, max_forward: float = 12.0) -> bool:
    """看到门 → 横移对齐到画面中心 → 按住 W 走过去；阶段文本变化即成功。

    ★ 为什么不用原版 ``process_random_door``（21:50 实机查明）：
      它把 ``detect_random_door()`` 的**标准帧坐标**（0~1920）拿去和
      ``win_x + width//2``（**屏幕绝对坐标**，我们窗口在 x=947 ⇒ 算成 1907）比较，
      于是永远认为"门在很左边"，一直往左横移到撞墙，永远走不进去。
      只有当游戏窗口恰好在 (0,0) 时两者才等价 —— 所以 M7A 全屏时没事，我们窗口化就中招。
    """
    import time as _t
    from sr_od.app.div_uni.m7a_compat import auto, log

    key_before = _stage_key()

    def advanced() -> bool:
        k = _stage_key()
        return k is not None and key_before is not None and k != key_before

    box = self.detect_random_door()
    if not box:
        return False
    # ① 横移对齐（标准帧中心 960，容差 100）
    for i in range(10):
        box = self.detect_random_door()
        if not box:
            break
        (x1, _y1), (x2, _y2) = box
        cx = (x1 + x2) // 2
        if abs(cx - 960) <= 100:
            log.debug("门已对齐（cx=%d）", cx)
            break
        key = "a" if cx < 960 else "d"
        log.debug("门在%s（cx=%d）⇒ 横移 %s", "左" if key == "a" else "右", cx, key)
        auto.press_key(key, wait_time=0.22)
    # ② 按住 W 走过去（必须 try/finally 松开，否则角色会一直走）
    log.info("按住 W 走向门（最多 %.0f 秒）", max_forward)
    auto.press_key_down("w")
    try:
        deadline = _t.monotonic() + max_forward
        while _t.monotonic() < deadline:
            _t.sleep(0.35)
            if advanced():
                log.info("进入门后阶段推进：%r → %r", before_stage, _stage_text())
                return True
    finally:
        auto.press_key_up("w")
    if advanced():
        return True
    log.info("走门未推进阶段（当前 %r）", _stage_text())
    return False


def _ours_advance_after_battle(self, before: str, max_wait: float = 20.0) -> bool:
    """走随意门进入下一区域；阶段文本变了就返回 True。

    ★ 21:46 实机：``process_battle_stage_finish()`` → ``process_random_door()`` **不会转视角**，
      而我们扫敌时把镜头转走了 ⇒ 门常在背后 ⇒ 它找 84 秒也找不到（然后白重进关卡）。
      所以这里先用 YOLO 找门，没找到就**转视角再找**，找到了才走。
    """
    import time as _t
    from sr_od.app.div_uni.m7a_compat import log

    key_before = _stage_key()

    def changed() -> bool:
        k = _stage_key()
        return k is not None and key_before is not None and k != key_before

    def door_visible() -> bool:
        try:
            return bool(self.detect_random_door())
        except Exception:                      # noqa: BLE001 - 找门失败不该炸流程
            return False

    for i in range(6):
        if changed():
            log.info("阶段已推进：%r → %r", before, _stage_text())
            return True
        if door_visible():
            log.info("看到随意门 ⇒ 执行走门（第 %d 次）", i + 1)
            if _walk_into_door(self, before, max_forward=12.0):
                return True
            self.process_battle_stage_finish()
            deadline = _t.monotonic() + max_wait
            while _t.monotonic() < deadline:
                if changed():
                    log.info("阶段已推进：%r → %r", before, _stage_text())
                    return True
                _t.sleep(1.5)
        else:
            log.info("当前视角没看到门 ⇒ 转视角找门（%d/6）", i + 1)
            _turn_camera(0.33)
            _t.sleep(0.4)
            if door_visible():
                continue
    return changed()


def _our_battle_stage(self):
    """战斗区处理（替换 M7A 版）。定案版。

    演进（每版都是实机撞出来的）：
      v1 直走 3 秒找名牌 → 撞墙/顶门时一步不动 ✗
      v2 四方向扫场 → 横移不改变朝向，敌人仍在侧后方 ✗
      v3 **原地转身扫一圈** → 实机 21:20 验证：转镜头后敌人进入视野、名牌立刻出现 ✓
      v4 **边走边打** → 实机 21:30 验证：第 2 步前压后即进战斗（4 秒）✓
      v5 战斗后走门 + **出口纪律** → 实机 21:33 发现：打完仗阶段号不前进（要走进随意门），
         而且阶段字符串不变时主循环**静默空转**（原版靠 current_stage="" 强制重处理破局）。
    """
    from sr_od.app.div_uni.m7a_compat import log

    before = _stage_text()
    for attempt in range(1, 5):
        log.info("接敌尝试 %d/4（阶段=%r）", attempt, before)

        found = _see_enemy() or _scan_enemy_by_turning()
        if not found:
            log.info("转身未发现 ⇒ 边走边转")
            for _ in range(3):
                _turn_camera(0.30)
                if _walk(6.0, sprint=False):
                    found = True
                    break
                if _see_enemy():
                    found = True
                    break

        if found:
            if _approach_and_attack(self):
                _wait_battle_end(self)
                log.info("战斗结束 ⇒ 走向随意门")
                if _ours_advance_after_battle(self, before):
                    return
                log.info("走门未推进 ⇒ 清空 current_stage 重试")
                log.info("走门后阶段未变，继续尝试")
                before = _stage_text() or before
            else:
                log.info("攻击后未进入战斗")

        # 没接敌 / 没进战斗：区域可能已清空 ⇒ 先走门
        log.info("尝试走随意门（区域可能已清空）")
        if _ours_advance_after_battle(self, before, max_wait=12.0):
            return
        before = _stage_text() or before

        if self.stage_finish:
            return
        log.info("重进关卡以重置位置（第 %d 次）", attempt)
        if self.process_re_enter():
            # ★ 21:51 实机：重进后**阶段字符串不变**（还是 1/20 战斗），
            #   主循环 check_stage 判定"阶段没变"就什么都不做 ⇒ 又静默空转。
            #   照 M7A 的破局办法（divergent_universe.py:421）清空 current_stage，
            #   让下一轮把它当成新阶段重新处理。
            log.info("重进成功 ⇒ 清空 current_stage，让主循环重新处理本阶段")
            self.current_stage = ""
            return
        new_stage = _stage_text()
        if new_stage:
            before = new_stage

    # ★ 关键出口：什么都推进不了时，把 current_stage 清空，让主循环**重新处理**本阶段
    #   （否则 check_stage 判定"阶段没变"就什么都不做，每 4 秒空转、日志一片安静）
    log.warning("接敌/走门/重进均未推进 ⇒ 重置 current_stage 以便重试")
    self.current_stage = ""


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
    # ★ 必须注册入口钩子：移植代码里 choose_level() 之前会 change_to("..._cycle"/"_normal")，
    #   没有钩子就会抛 NotImplementedError（干跑时实测踩到）。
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
        # ★ 用我们的入口替换它的 re-enter（见 _our_re_enter 的注释）
        du.process_re_enter = types.MethodType(_our_re_enter, du)
        # ★ 战斗区找怪换成"四方向扫场"版（见 _our_battle_stage 的注释）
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
            except Exception:                   # noqa: BLE001
                pass
        bridge.uninstall_bridge()
        try:
            entry.install_entry_hook(False)       # 注销钩子，避免污染后续调用
        except Exception:                          # noqa: BLE001
            from sr_od.app.div_uni.m7a_compat import screen as _screen
            _screen.set_entry_hook(None)
        log.info("桥接已卸载（结果=%r）", ok)


def dry_run(controller, *, size: tuple[int, int] = (1920, 1080)) -> dict:
    """不启动游戏的自检：只验证桥接与界面判别链路是否通。

    返回一份摘要，便于"改完代码先自检"（AGENTS 的规矩）。
    """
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
