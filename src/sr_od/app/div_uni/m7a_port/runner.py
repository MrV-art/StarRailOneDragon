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
