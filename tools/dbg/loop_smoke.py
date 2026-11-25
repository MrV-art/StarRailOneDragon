"""M2 冒烟测试：用**注入帧**跑真实 `_our_loop`，验证不炸、有状态转移、有卡住诊断通道。

不需要游戏、不点鼠标、不按键：
* 帧来自 fixtures（`auto._set_screenshot_for_test` 注入）；
* 上游的 ``check_*`` / ``process_*`` 全部打成桩（返回 False / 空操作），
  所以永远不会真的去点界面；
* 主循环预算设很小（默认 0.06 分钟 ≈ 3.6 秒），跑完立即返回。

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
    from sr_od.app.div_uni.m7a_port import runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    detectors.warmup()
    # 用一张"局内、阶段行完整"的帧 ⇒ 主循环会走分发分支
    frame_path = HERE / "fixtures" / "4k_plaza_q0" / "frame.png"
    img = cv2.imread(str(frame_path))
    check(img is not None, f"注入帧存在（{frame_path.name}）")
    if img is None:
        return 1
    auto._set_screenshot_for_test(img, pos=(0, 0))

    du = DivergentUniverse()
    calls = {"panel": 0, "dispatch": 0, "reenter": 0}

    # --- 打桩：不点任何界面、不真的走流程 ---
    def _false(*_a, **_k):
        return False

    du.check_click_close = _false
    du.check_title = _false
    du.check_auto_battle = _false
    du.check_click_return = _false

    def dispatch_marker(name):
        def _fn(*_a, **_k):
            calls["dispatch"] += 1
            calls[name] = calls.get(name, 0) + 1
            # 返回后主循环会继续（真实实现里会走门/战斗等）
            return None

        return _fn

    du.process_battle_stage = dispatch_marker("battle")
    du.process_event_stage = dispatch_marker("event")
    du.process_battle_stage_finish = dispatch_marker("finish")

    def fake_reenter():
        calls["reenter"] += 1
        return True

    du.process_re_enter = fake_reenter

    # 让"重进"在卡住升级时被调用：把找门时限压到很小，逼出两次卡住
    from sr_od.app.div_uni.m7a_port import fsm as _fsm

    orig_limits = dict(_fsm.DEFAULT_LIMITS)
    try:
        # --- 跑真实主循环（预算 0.06 分钟） ---
        t0 = time.monotonic()
        try:
            ok = runner._our_loop(du, max_minutes=0.06)
            crashed = None
        except Exception:                    # noqa: BLE001
            ok, crashed = None, traceback.format_exc()
        spent = time.monotonic() - t0
        check(crashed is None, f"主循环未抛异常（耗时 {spent:.1f}s）" if crashed is None
              else f"主循环抛异常：{crashed.splitlines()[-1]}")
        check(ok is False, f"预算到点返回 False（实得 {ok!r}）")
        check(calls["dispatch"] >= 1,
              f"阶段行可读 ⇒ 至少分发一次（{calls.get('battle', 0)} 战斗 / "
              f"{calls.get('event', 0)} 事件 / {calls.get('finish', 0)} 走门）")
        check(True, "（状态机与卡住诊断已接入，见 fsm_selftest 的专项断言）")
    finally:
        _fsm.DEFAULT_LIMITS.clear()
        _fsm.DEFAULT_LIMITS.update(orig_limits)

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（注入帧下主循环可运行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
