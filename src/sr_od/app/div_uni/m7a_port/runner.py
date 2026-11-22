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
    log.info("重新进入关卡（使用我们的入口实现）")
    started = time.monotonic()

    # ① 回到"有继续进度"的那一屏
    ok = entry.resume_to_mode_select(timeout=timeout)
    if not ok:
        log.info("轻量返回失败，改用完整入口（不自动续档）")
        ok = entry.navigate_to_mode_select(timeout=min(240.0, timeout), enter_run=False)
    if not ok:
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


def _our_battle_stage(self):
    """战斗区处理（替换 M7A 版）：**四方向扫场**找怪，再复用它的进战斗/重进逻辑。

    为什么替换（★ 2026-11-23 00:32 实测）：
      输入完全正常（A/D/W/S 都有 16~52 的画面差），但 M7A 的战斗区只会
      "按住 W 直走 3 秒找敌人名牌"。续档进来时角色常贴着**栏杆/墙**，
      W 一步都走不动 ⇒ 永远"未检测到敌对目标" ⇒ 盲目攻击 ⇒ 重进关卡，死循环。
      实测那一帧：角色正面顶在栏杆上，W 的画面差只有 3.29。

      这里改成：先直走 3 秒；没看到敌人就依次 右横移→左横移→后退 再走，
      每个方向都看敌人名牌；仍找不到才回退到攻击 + ``process_re_enter``。
    """
    from sr_od.app.div_uni.m7a_compat import auto, log

    # ★ 2026-11-23 00:55 实机：只走 3 秒时四个方向都没看到敌人名牌。
    #   差分宇宙的「战斗」区，怪通常聚在**门附近**，从入口走过去要 8~12 秒。
    #   所以每段走得更远；_walk 内部一旦看到名牌就提前停（不会白跑）。
    plans = [
        ("直走12秒", None, 12.0, 0.0),
        ("右横移后走8秒", "d", 8.0, 1.2),
        ("左横移后走12秒", "a", 12.0, 2.4),
        ("后退后走8秒", "s", 8.0, 1.2),
    ]
    for label, strafe, walk_secs, strafe_secs in plans:
        if strafe:
            log.info("扫场：%s", label)
            _strafe(strafe, strafe_secs)
        else:
            log.info("扫场：%s", label)
        if _walk(walk_secs):
            log.info("检测到敌对目标（%s 阶段）", label)
            break
    else:
        # ★★ 2026-11-23 01:00 实机取证：角色已经站在粉色门边，右下角**明显有敌人**
        #   （发蓝光的幻造生物），但顶部敌人名牌**没有出现** —— 名牌只在靠近/锁定敌人才显示。
        #   所以"看不到名牌 ⇒ 没敌人"是错的。真机画面 HUD 显示「0/1」，意思是还要打掉一组怪。
        #   这里改成人类打法：**朝画面中心点击攻击（游戏里点击地面 = 朝该方向攻击并突进）**，
        #   配合前压，直到阶段图标消失（= 进战斗）或抬头看到名牌。
        log.info("四个方向都没看到名牌 ⇒ 战斗扫荡（朝中心攻击+前压）")
        for rnd in range(8):
            auto.mouse_click(960, 540)          # 朝画面中心攻击（带位移）
            time.sleep(0.5)
            if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
                log.info("阶段图标消失 ⇒ 已进入战斗（第 %d 轮）", rnd + 1)
                break
            if _see_enemy():
                log.info("扫荡第 %d 轮看到敌人名牌", rnd + 1)
                break
            _walk(1.2, sprint=False, stop_on_enemy=False)
        else:
            log.info("扫荡 8 轮仍无战斗迹象 ⇒ 重进关卡")
            if self.stage_finish or self.process_re_enter():
                return
            return
        # 进战斗 / 见到敌人后，交给统一的收尾（等战斗结束、点空白、判阶段）
        time.sleep(1.0)
        for _ in range(100):
            if self.check_click_close() or self.check_title():
                time.sleep(2)
            else:
                break
        if self.stage_finish:
            return
        if self.process_re_enter():
            return
        return

    # 看到敌人：有 F 提示就走交互，否则直接攻击进战斗（与 M7A 同构）
    if auto.find_element("./assets/images/share/base/F.png", "image", 0.9, crop=F_CROP):
        log.info("按 F 交互")
        auto.press_key("f")
        time.sleep(2)
        for _ in range(100):
            if self.check_click_close() or self.check_title():
                time.sleep(2)
            else:
                break
        if self.stage_finish or self.process_re_enter():
            return
        return

    log.info("尝试进入战斗")
    for _ in range(5):
        auto.press_mouse()
        time.sleep(0.5)
        if auto.find_element(STAGE_TEMPLATE, "image", 0.9, crop=STAGE_CROP) is None:
            break
    # 进战斗后交给移植代码原有的收尾逻辑
    for _ in range(100):
        if self.check_click_close() or self.check_title():
            time.sleep(2)
        else:
            break
    if self.stage_finish:
        return
    if self.process_re_enter():
        return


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
