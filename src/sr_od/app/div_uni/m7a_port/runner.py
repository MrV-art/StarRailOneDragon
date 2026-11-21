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

from typing import Optional

from sr_od.app.div_uni.m7a_compat import log
from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
from sr_od.app.div_uni.m7a_port import entry
from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse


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

    ok = False
    try:
        if ensure_entry:
            if not entry.navigate_to_mode_select():
                log.error("入口导航失败，放弃本局")
                return False
        else:
            log.info("跳过入口导航（调用方保证已在差分宇宙界面）")

        du = DivergentUniverse()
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
