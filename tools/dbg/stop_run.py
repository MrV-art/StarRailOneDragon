# -*- coding: utf-8 -*-
# 排查工具（非单步）：停后台跑局/监控 + 立刻释放按键。
"""停掉连续跑/监控并**立刻**释放按键（2026-12-23 走过门事故的防再犯）。

事故（2026-12-23 12:06，run59）：我 `job_kill` 之后隔了 ~10 秒才发 keyup；其间进程正死在
``_door_walk_step`` 的 ``time.sleep(step_s)`` 里（W 已按下、keyup 行还没执行）——
**强杀不跑 finally/atexit** ⇒ W 卡住 → 角色自己一路往前走 → **走过门**
（12:06:32 帧 0111 人在大厅中间、门正前方；12:30:36 帧 0112 已在右侧墙边、门在左边远处）。
之后 run60 从错误位置起跑：门在侧后方、门态时有时无 → 「刚见过睁眼门」只兜 2 步 →
盲走 3s 撞售货机 ⇒ 画面 5 步不变卡住。

规矩（2026-11-15 作者「强杀自动化 = 按键卡住」）：**任何取消后台任务之后，必须立刻释放按键**。
本工具把「kill → 游戏窗口前置 → KEYUP → GetAsyncKeyState 复查」一条命令做完：

    python tools\\dbg\\stop_run.py               # 停 run_continuous + 监控（watch_screen / choice_confirm_watch）→ 释放按键
    python tools\\dbg\\stop_run.py --only-watch  # 只停监控脚本（不杀跑局）
    python tools\\dbg\\stop_run.py --keep        # 不杀进程，只释放按键（= release_keys.py）

⚠️ `job_kill` 之后**同一轮**就调本工具（别在中间插查日志/写脚本）—— 这是这次踩到的坑。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

#: 会按住键的跑局进程
KILL_PATTERNS = ("run_continuous",)
#: 只截图、不按键的监控进程（一起停掉，免得白跑）
WATCH_PATTERNS = ("watch_screen", "choice_confirm_watch")


def _find(patterns) -> list[tuple[int, str]]:
    import psutil

    out: list[tuple[int, str]] = []
    me = os.getpid()
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            pid = int(p.info.get("pid") or 0)
            cmd = " ".join(p.info.get("cmdline") or [])
        except Exception:  # noqa: BLE001
            continue
        if not pid or pid == me or not cmd:
            continue
        if "stop_run" in cmd:              # 别把自己（或同命令的包装）算进去
            continue
        if any(k in cmd for k in patterns):
            out.append((pid, cmd[:140]))
    return out


def _kill(hits) -> None:
    import psutil

    for pid, cmd in hits:
        try:
            psutil.Process(pid).kill()
            print(f"  killed pid={pid}  {cmd}")
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠ kill pid={pid} 失败：{exc}")


def main() -> int:
    ap = argparse.ArgumentParser(description="停连续跑/监控并释放按键")
    ap.add_argument("--keep", action="store_true", help="不杀进程，只释放按键")
    ap.add_argument("--only-watch", action="store_true", help="只停监控脚本（不杀跑局）")
    args = ap.parse_args()

    if not args.keep:
        pats = WATCH_PATTERNS if args.only_watch else (KILL_PATTERNS + WATCH_PATTERNS)
        hits = _find(pats)
        print(f"停进程：命中 {len(hits)} 个")
        _kill(hits)
        time.sleep(0.3)

    # 释放按键：release_keys（前置游戏窗口 → 逐个 KEYUP → GetAsyncKeyState 复查）
    import release_keys

    rc = release_keys.main()
    if rc == 0:
        print("  ✓ stop_run 完成：进程已停、按键已释放（复查通过）")
    else:
        print("  ✗ stop_run：按键复查未通过（见上面 release_keys 输出）")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
