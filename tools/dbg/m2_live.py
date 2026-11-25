"""M2 实机验证：跑一局差分宇宙，观察**状态机转移**与**卡住自诊断**是否真的出现。

这是 M2 的最后一条验收（离线测试已证明逻辑，这条要实机证明"卡住时能自报"）。

用法（谷段跑）::

    python tools\\dbg\\m2_live.py --minutes 12
    python tools\\dbg\\m2_live.py --minutes 12 --no-session      # 不录帧（省磁盘）

流程
----
1. 接管游戏窗口 → attach M0 session（帧库 + 事件，默认 1 fps）；
2. 若不在差分宇宙局内则进局；
3. 装上移植版的四个处理器（re_enter / battle_stage / stage_finish / event_stage），
   跑 ``runner._our_loop``（状态机驱动版）；
4. 收尾：释放按键 → 生成回放页 → 汇总本局出现的「状态转移」与「卡住诊断」。

注意
----
* 只在 DeepSeek API 谷段跑（峰段：周一至周五 09:00–12:00、14:00–18:00）；
* 全程用 CaptureGate 单点截图（M0 保证），非并发截图；
* 按 F 走低频单次 + 稳定确认 + 冷却（作者要求，勿改）；
* 收尾必做：释放按键、清进程、关游戏。
"""

from __future__ import annotations

import argparse
import json
import sys
import types
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

import dbg  # noqa: E402


def _start_focus_keeper(interval: float = 15.0):
    """前台保活线程：每 interval 秒确认游戏窗口是前台，不是就拉回来。

    ★ 2026-11-25 20:0x：实机跑的时候角色"原地不动、镜头不转"（画面差恒 ~1.0），
      而单独探针里同样的 _walk / _turn_camera 差分是 10~18 ⇒ 差别就在**前台**。
      后台 python 进程不会抢焦点，但别的窗口（终端/IDE）可能抢走游戏焦点。
    """
    import threading
    import time as _t

    import win32gui

    state = {"hwnd": None, "fixes": 0}

    def loop():
        while not state.get("stop"):
            _t.sleep(interval)
            try:
                hs = []
                win32gui.EnumWindows(
                    lambda h, _: hs.append(h) if (win32gui.IsWindowVisible(h)
                                                  and "星穹铁道" in win32gui.GetWindowText(h)) else None,
                    None)
                if not hs:
                    continue
                state["hwnd"] = hs[0]
                if win32gui.GetForegroundWindow() != hs[0]:
                    win32gui.SetForegroundWindow(hs[0])
                    state["fixes"] += 1
            except Exception:                # noqa: BLE001
                pass

    th = threading.Thread(target=loop, daemon=True)
    th.start()
    return state


def _read_stuck(session_dir: Path) -> tuple[int, int]:
    """回读 session：统计卡住诊断与状态转移条数。"""
    stuck = transitions = 0
    ev = session_dir / "events.jsonl"
    if not ev.is_file():
        return 0, 0
    for line in ev.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except Exception:                    # noqa: BLE001
            continue
        if e.get("kind") == "detect" and (e.get("data") or {}).get("name") == "stuck":
            stuck += 1
        if e.get("kind") == "state":
            transitions += 1
    return stuck, transitions


def main() -> int:
    ap = argparse.ArgumentParser(description="M2 实机验证（状态机 + 卡住诊断）")
    ap.add_argument("--minutes", type=float, default=12.0, help="主循环预算（分钟）")
    ap.add_argument("--fps", type=float, default=1.0, help="录制帧率")
    ap.add_argument("--name", default="m2live", help="session 名字后缀")
    ap.add_argument("--no-session", action="store_true", help="不录帧")
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import entry, runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("✗ 找不到游戏窗口（先启动游戏）")
        return 2

    sess = None
    if not args.no_session:
        sess = dbg.attach(ctl, name=args.name, fps=args.fps, note="M2 实机验证")
        print(f"  录像 session：{sess.dir}")

    bridge.install_bridge(ctl)
    entry.install_entry_hook()
    print(f"  起始：界面={screen.current_screen(refresh=True)!r} 局内={screen.is_in_run()}")
    if not screen.is_in_run():
        print("  不在局内 ⇒ 进局…")
        if not runner.ensure_ready(ctl, enter_run=True):
            print("  ✗ 未能进局")
            bridge.uninstall_bridge()
            if sess:
                dbg.detach()
            return 1
    print(f"  进局：阶段={runner._stage_text()!r}")
    keeper = _start_focus_keeper(15.0)
    print("  前台保活已启动（每 15 秒确认游戏在前台）")

    du = DivergentUniverse()
    du.process_re_enter = types.MethodType(runner._our_re_enter, du)
    du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
    du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
    du.process_event_stage = types.MethodType(runner._our_event_stage, du)

    ok = False
    try:
        ok = runner._our_loop(du, max_minutes=args.minutes)
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("M2 实机验证收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        try:
            keeper["stop"] = True
        except Exception:                    # noqa: BLE001
            keeper = None
        info = dbg.detach() if sess else None

    print(f"  主循环结果：{ok!r}  最终阶段={runner._stage_text()!r}")
    if info:
        sdir = Path(str(info.get("dir")))
        stuck, trans = _read_stuck(sdir)
        print(f"  session：帧 {info.get('frames')}  事件 {info.get('events')}"
              f"  状态转移 {trans}  **卡住诊断 {stuck}**")
        print(f"  回放页：{info.get('replay')}")
        print(f"  gate 统计：{info.get('gate')}")
        if stuck == 0:
            print("  提示：本局没有触发卡住诊断（可能是顺利推进，或预算内没到时限）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
