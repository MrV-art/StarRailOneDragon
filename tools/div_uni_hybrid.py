#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""div_uni_hybrid —— 「我们的移植版」先跑，跑不动就交给三月七助手跑完。

为什么这样设计（2026-11-24 凌晨定案）
------------------------------------
移植版目前**能**：冷启动进局、选面具/选方程、接敌（转身扫描+边走边打）、战斗取胜出奖励。
移植版还**不能**稳定做到：战斗后找到随意门并推进区域（M7A 的走门逻辑依赖
"窗口在 (0,0)" 的坐标假设，我们已经用自写的 `_walk_into_door` 绕过一半）。

所以本工具做成两段式：

    Phase A  我们的移植版跑 loop，用「阶段号是否推进」当进度信号；
             超过预算（默认 10 分钟）或连续 2 次没推进 ⇒ 判定跑不动
    Phase B  交给 M7A 的 `divergent` 任务（它自己会处理"未结算对局"，
             已知能完整跑完一局：2026-11-23 实测 13/13、21 分 50 秒）

好处：**今天就能端到端自动跑完一局**，同时 Phase A 的日志继续为移植版积累素材。

用法（用本工程的 venv python）::

    python tools\\div_uni_hybrid.py                # 默认参数
    python tools\\div_uni_hybrid.py --phase-a-minutes 6 --phase-b-max-minutes 40

退出码：0 = 有一方跑完；1 = 两段都没跑成。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
VenvPython = PROJECT / ".venv" / "Scripts" / "python.exe"
M7A_DIR = Path(r"D:\_GAME_miHoYo_Star Rail_March7thAssistant")
M7A_EXE = M7A_DIR / "m7a.exe"
DEBUG_DIR = PROJECT / "debug"
GAME_EXE = Path(r"S:\_GAME_miHoYo_Star Rail\Star Rail\Game\StarRail.exe")
GAME_TITLE = "崩坏：星穹铁道"


def _game_window() -> int:
    """返回游戏窗口 hwnd；没有则 0。"""
    try:
        import win32gui
    except Exception:                                  # noqa: BLE001
        return 0
    found = []

    def cb(h, _):
        try:
            if win32gui.IsWindowVisible(h) and GAME_TITLE in win32gui.GetWindowText(h):
                found.append(h)
        except Exception:                              # noqa: BLE001
            pass

    win32gui.EnumWindows(cb, None)
    return found[0] if found else 0


def ensure_game_window(timeout: float = 210.0, game_exe: Path | None = None) -> bool:
    """没有游戏窗口就自己拉起游戏并等窗口出现。

    ★ 2026-11-24 上午补：此前流水线要求"游戏已经在跑"，否则 init_game_win 直接失败；
      而我们的入口又没有启动器逻辑（M7A 才会拉游戏）。这里补上，让流水线自洽。
    """
    if _game_window():
        print("   游戏窗口已在")
        return True
    exe = game_exe or GAME_EXE
    if not exe.is_file():
        print(f"   ✗ 找不到游戏 exe：{exe}")
        return False
    print(f"   启动游戏：{exe}")
    subprocess.Popen([str(exe)], cwd=str(exe.parent),
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        time.sleep(3)
        if _game_window():
            print(f"   游戏窗口已出现（{(time.monotonic() - started):.0f} 秒）")
            return True
    print("   ✗ 等游戏窗口超时")
    return False

#: 阶段行（子进程日志里出现的就是这个格式）
_STAGE_LINE = re.compile(r"当前阶段\s*(\d+)/(\d+)#*，第([一二三])位面，区域：(\S+)")


def _release_keys(why: str) -> None:
    """强制收尾：聚焦游戏窗口并释放所有按键（强杀正在按键的进程会留下卡键）。"""
    code = f'''
import sys
sys.path.insert(0, r"{PROJECT / 'src'}")
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
ctl = PcControllerBase(screenshot_method="mss")
ctl.game_win.win_title = "崩坏：星穹铁道"
if ctl.init_game_win():
    bridge.install_bridge(ctl)
    b = bridge.current_input()
    if b:
        b.release_all_keys({why!r})
    bridge.uninstall_bridge()
print("keys released")
'''
    try:
        subprocess.run([str(VenvPython), "-c", code], timeout=90,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    except Exception:                                  # noqa: BLE001
        pass


def _child_code(log_file: str, plan_minutes: float = 90.0) -> str:
    return f'''
import sys, os, types, time
sys.path.insert(0, r"{PROJECT / 'src'}")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ["SR_OD_M7A_LOG_FILE"] = r"{log_file}"
PLAN_MINUTES = {plan_minutes}
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from sr_od.app.div_uni.m7a_compat import screen, one_dragon_bridge as bridge
from sr_od.app.div_uni.m7a_port import entry, runner
from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

ctl = PcControllerBase(screenshot_method="mss")
ctl.game_win.win_title = "崩坏：星穹铁道"
assert ctl.init_game_win()
bridge.install_bridge(ctl)
entry.install_entry_hook()
print("PHASE_A_START 界面=%r 局内=%r" % (screen.current_screen(refresh=True), screen.is_in_run()), flush=True)
if not runner.ensure_ready(ctl, enter_run=True):
    print("PHASE_A_NOT_READY", flush=True)
    bridge.uninstall_bridge(); sys.exit(3)
du = DivergentUniverse()
du.process_re_enter = types.MethodType(runner._our_re_enter, du)
du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
try:
    # ★ 用自研主循环（OCR 阶段行分发）：上游 loop() 依赖 stage.png 门槛，
    #   这一版实测 stage.png 只有 0.16 ⇒ 整条流程不会被调用（2026-11-24 12:06）
    ok = runner._our_loop(du, max_minutes=PLAN_MINUTES)
    print("PHASE_A_DONE ok=%r" % ok, flush=True)
finally:
    b = bridge.current_input()
    if b:
        b.release_all_keys("phase A 收尾")
    bridge.uninstall_bridge()
'''


def phase_a(minutes: float, log_path: Path, stall_limit: int = 4,
            game_exe: Path | None = None) -> dict:
    """跑我们的移植版；返回 {'advanced': 最大阶段号, 'stages': [...], 'why': ...}。"""
    if not ensure_game_window(game_exe=game_exe):
        return {"advanced": 0, "stages": [], "why": "游戏无法启动"}
    if log_path.exists():
        log_path.unlink()
    child_src = DEBUG_DIR / "_hybrid_child.py"
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    child_src.write_text(_child_code(str(log_path), max(5.0, minutes + 5.0)), encoding="utf-8")

    print(f"=== Phase A：移植版 loop（预算 {minutes:.0f} 分钟）===")
    proc = subprocess.Popen([str(VenvPython), str(child_src)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    started = time.monotonic()
    stages: list[tuple] = []
    same_stall = 0
    why = "超时"
    try:
        while True:
            if proc.poll() is not None:
                why = "子进程自行结束"
                break
            if time.monotonic() - started > minutes * 60:
                why = "达到时间预算"
                break
            if log_path.exists():
                try:
                    text = log_path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    text = ""
                found = _STAGE_LINE.findall(text)
                for cur, total, plane, station in found:
                    key = (cur, total, plane, station)
                    if not stages or stages[-1] != key:
                        stages.append(key)
                        same_stall = 0
                        print(f"   阶段推进 → {cur}/{total} 第{plane}位面 {station}")
                        break
                else:
                    if stages:
                        same_stall += 1
                        if same_stall >= stall_limit * 30:      # 每轮 2 秒
                            why = f"连续 {stall_limit} 分钟没有推进"
                            break
            time.sleep(2)
    finally:
        if proc.poll() is None:
            print(f"   停止 Phase A（{why}）")
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        _release_keys("hybrid phase A 收尾")

    best = max((int(s[0]) for s in stages), default=0)
    print(f"   Phase A 结果：最高阶段 {best}，记录 {len(stages)} 次推进，结束原因={why}")
    return {"advanced": best, "stages": stages, "why": why}


def _latest_run_log() -> Path | None:
    runs = M7A_DIR / "logs" / "runs"
    if not runs.is_dir():
        return None
    logs = sorted(runs.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[0] if logs else None


def _run_completed(log: Path | None) -> bool:
    """M7A 的运行日志里出现「差分宇宙已完成」就算真跑完。"""
    if log is None or not log.is_file():
        return False
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "差分宇宙已完成" in text


def phase_b(max_minutes: float) -> int:
    """交给 M7A 的 divergent 任务跑（它自己会结算未完成的对局）。"""
    print(f"\n=== Phase B：交给三月七助手（divergent，最多 {max_minutes:.0f} 分钟）===")
    if not M7A_EXE.is_file():
        print(f"   ✗ 找不到 {M7A_EXE}")
        return -1
    cmd = [str(M7A_EXE), "divergent", "--after-finish", "None"]
    print("   命令：", " ".join(cmd))
    before_log = _latest_run_log()
    try:
        # ★ 必须喂 stdin：m7a.exe 收尾会「按回车键关闭窗口」（utils\console.pause_on_success），
        #   stdin 关着就抛 EOFError 并让退出码变成 1 —— 游戏明明成功了却被记成失败（01:37 踩到）。
        proc = subprocess.run(cmd, cwd=str(M7A_DIR), timeout=max_minutes * 60,
                              input="\n\n", capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        print("   ✗ Phase B 超时")
        return -2
    tail = (proc.stdout or "").strip().splitlines()[-12:]
    for line in tail:
        print("   " + line[:150])

    after_log = _latest_run_log()
    completed = _run_completed(after_log) and after_log != before_log
    print(f"   M7A 退出码 = {proc.returncode}；日志判定「差分宇宙已完成」= {completed}")
    if completed:
        print(f"   完成日志：{after_log}")
        return 0
    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="移植版优先、M7A 兜底的差分宇宙流水线")
    ap.add_argument("--phase-a-minutes", type=float, default=10.0)
    ap.add_argument("--phase-b-max-minutes", type=float, default=45.0)
    ap.add_argument("--game-exe", default="", help="游戏 exe 路径（默认识别本机星铁）")
    ap.add_argument("--skip-a", action="store_true", help="跳过移植版，直接交给 M7A")
    ap.add_argument("--skip-b", action="store_true", help="只跑移植版")
    args = ap.parse_args()

    log_path = DEBUG_DIR / "hybrid_phase_a.log"
    result_a = {"advanced": 0, "stages": [], "why": "跳过"}
    if not args.skip_a:
        result_a = phase_a(args.phase_a_minutes, log_path,
                           game_exe=Path(args.game_exe) if args.game_exe else None)

    if args.skip_b:
        return 0 if result_a["advanced"] else 1

    rc = phase_b(args.phase_b_max_minutes)
    print("\n=== 汇总 ===")
    print(f"   Phase A（移植版）：最高阶段 {result_a['advanced']}（{result_a['why']}）")
    print(f"   Phase B（M7A）   ：退出码 {rc}（0 = 成功）")
    return 0 if (result_a["advanced"] or rc == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
