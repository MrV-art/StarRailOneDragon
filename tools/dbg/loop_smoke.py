"""M2 冒烟测试：用**注入帧**跑真实 `_our_loop`，验证不炸、有状态转移、判据调用签名正确。

不需要游戏、不点鼠标、不按键：
* 帧来自 fixtures（`auto._set_screenshot_for_test` 注入）；
* 上游的 ``check_*`` / ``process_*`` 全部打成桩（返回 False / 空操作），永远不会真的去点界面；
* 三个昂贵判据（F 提示 / 门图标 / 敌人名牌）被包一层，**记录调用签名** ——
  这条断言来自 2026-11-25 我自己踩的 bug：曾把无参的 ``_see_enemy()`` 写成 ``fn(self)``，
  TypeError 被 except 吞掉 ⇒ 诊断里"敌人"永远显示"无"。
* 主循环预算很小（默认 0.06 分钟 ≈ 3.6 秒），跑完立即返回。

用法::

    python tools\\dbg\\loop_smoke.py
退出码 0 = 通过。
"""

from __future__ import annotations

import sys
import time
import traceback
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

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    import cv2

    from dbg import detectors

    print("=" * 66)
    print("M2 冒烟测试：注入帧跑 _our_loop（不需要游戏）")
    print("=" * 66)

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import fsm as _fsm
    from sr_od.app.div_uni.m7a_port import runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    detectors.warmup()
    frame_path = HERE / "fixtures" / "4k_plaza_q0" / "frame.png"
    img = cv2.imread(str(frame_path))
    check(img is not None, f"注入帧存在（{frame_path.name}）")
    if img is None:
        return 1
    auto._set_screenshot_for_test(img, pos=(0, 0))

    du = DivergentUniverse()
    calls: dict[str, int] = {"dispatch": 0}

    def _false(*_a, **_k) -> bool:
        return False

    du.check_click_close = _false
    du.check_title = _false
    du.check_auto_battle = _false
    du.check_click_return = _false

    def dispatch_marker(name: str):
        def _fn(*_a, **_k):
            calls["dispatch"] += 1
            calls[name] = calls.get(name, 0) + 1
            return None

        return _fn

    du.process_battle_stage = dispatch_marker("battle")
    du.process_event_stage = dispatch_marker("event")
    du.process_battle_stage_finish = dispatch_marker("finish")
    du.process_re_enter = lambda *a, **k: True

    # ★ 2026-12-01：`_our_loop` 已改为**优先调 `flow_step_once()`**（唯一实现），
    #   旧三个 process_* 只在其明确"暂不处理"时回退。
    #   所以冒烟用例也要把单步入口算作一次"分发"，否则会把"走了新路径"误判成"没分发"（实测就是这样红的）。
    _orig_step_once = runner.flow_step_once

    def _step_marker(*_a, **_k):
        calls["dispatch"] += 1
        calls["step_once"] = calls.get("step_once", 0) + 1
        return "冒烟：单步已执行"

    runner.flow_step_once = _step_marker

    # --- 包一层三个判据：记录调用签名（必须全是无参） ---
    arg_lens: list[int] = []
    orig = (runner._f_prompt, runner._door_icon, runner._see_enemy)

    def wrap(fn):
        def inner(*a, **_k):
            arg_lens.append(len(a))
            return False

        return inner

    runner._f_prompt = wrap(orig[0])
    runner._door_icon = wrap(orig[1])
    runner._see_enemy = wrap(orig[2])

    ok = None
    crashed = None
    spent = 0.0
    try:
        t0 = time.monotonic()
        try:
            ok = runner._our_loop(du, max_minutes=0.06)
        except Exception:                    # noqa: BLE001
            crashed = traceback.format_exc()
        spent = time.monotonic() - t0
    finally:
        runner._f_prompt, runner._door_icon, runner._see_enemy = orig
        runner.flow_step_once = _orig_step_once
        _fsm.DEFAULT_LIMITS.clear()
        _fsm.DEFAULT_LIMITS.update({
            _fsm.TASK_FIGHTING: 240.0,
            _fsm.TASK_HUNTING_DOOR: 150.0,
            _fsm.TASK_APPROACHING_DOOR: 60.0,
            _fsm.TASK_PANEL: 90.0,
            _fsm.TASK_IDLE: 120.0,
            _fsm.WORLD_IN_RUN_NO_STAGE: 90.0,
            _fsm.WORLD_UNKNOWN: 90.0,
        })

    if crashed:
        check(False, f"主循环抛异常：{crashed.splitlines()[-1]}")
    else:
        check(True, f"主循环未抛异常（耗时 {spent:.1f}s）")
    check(ok is False, f"预算到点返回 False（实得 {ok!r}）")
    check(calls.get("dispatch", 0) >= 1,
          f"阶段行可读 ⇒ 至少分发一次（战斗 {calls.get('battle', 0)} / "
          f"事件 {calls.get('event', 0)} / 走门 {calls.get('finish', 0)} / "
          f"单步 {calls.get('step_once', 0)}）")
    check(bool(arg_lens) and all(n == 0 for n in arg_lens),
          f"三个判据均按无参调用（共 {len(arg_lens)} 次，带参 {sum(1 for n in arg_lens if n)} 次）")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（注入帧下主循环可运行、判据调用签名正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
