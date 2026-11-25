"""M3-A2 离线自测：`_approach_target` 的**分段接近 + 绕障转向 + F 门控**。

背景（2026-11-25 18:30 定性，`debug/evbox_frame.png`）：
铸造区的「造物调试台」在**街对面墙上**，角色这边隔着栏杆/花坛，
原来的"瞄准一次 + 直走 14 秒"会被挡停（实机 14 分钟 0 推进）。

本测试用打桩把三种情形跑一遍（不需要游戏）：
1. **一直走不动**（画面指纹不变）⇒ 应触发绕障转向；
2. **正常走动**（指纹变化）⇒ 不该乱转；
3. **出现 F 提示** ⇒ 应只按一次并返回成功；
4. **阶段推进** ⇒ 立即返回成功。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


class Ctx:
    """记录打桩函数被调用的次数。"""

    def __init__(self):
        self.turn = 0
        self.walk = 0
        self.press = 0
        self.frames = 0


def run_case(label, *, sig_series, f_after=None, stage_changes_after=None,
             seconds=6.0, box=None):
    """跑一次 _approach_target，返回 (结果, Ctx)。"""
    from sr_od.app.div_uni.m7a_port import runner

    ctx = Ctx()
    orig = {n: getattr(runner, n) for n in
            ("_walk", "_screen_sig", "_sig_diff", "_f_prompt", "_press_f_series",
             "_turn_camera", "_turn_to_door", "_stage_key")}
    state = {"i": 0, "key": ("2", "13", "一", "铸造")}

    def inc(name, by=1):
        setattr(ctx, name, getattr(ctx, name) + by)

    def next_sig():
        state["i"] += 1
        return sig_series(state["i"])

    def _fake_walk(*a, **k):
        inc("walk")
        time.sleep(0.02)          # 真实 _walk(0.5) 会耗时；桩里给一点，避免循环空转几十万次
        return False

    runner._walk = _fake_walk
    runner._screen_sig = next_sig
    runner._sig_diff = lambda a, b: 0.0 if a == b else 99.0
    runner._turn_camera = lambda dx: inc("turn")
    runner._turn_to_door = lambda _s, box, max_steps=1: None
    runner._press_f_series = lambda key0=None: (inc("press"), True)[1]
    runner._f_prompt = lambda: (f_after is not None and ctx.walk >= f_after)
    if stage_changes_after is None:
        runner._stage_key = lambda: state["key"]
    else:
        def _sk():
            if ctx.walk >= stage_changes_after:
                return ("3", "13", "一", "事件")
            return state["key"]

        runner._stage_key = _sk

    class FakeSelf:
        pass

    try:
        ok = runner._approach_target(FakeSelf(), (lambda: box), max_seconds=seconds, key0=("2", "13", "一", "铸造"))
    finally:
        for n, f in orig.items():
            setattr(runner, n, f)
    print(f"  {label}: ok={ok} 走={ctx.walk} 转={ctx.turn} 按F={ctx.press}")
    return ok, ctx


def main() -> int:
    print("=" * 66)
    print("M3-A2 离线自测：分段接近 + 绕障转向（不需要游戏）")
    print("=" * 66)

    # 1) 一直走不动 ⇒ 应转向绕障
    ok, ctx = run_case("一直走不动", sig_series=lambda i: [0] * 10, seconds=4.0,
                       box=((800, 300), (960, 500)))
    check(ctx.turn >= 1, f"走不动时触发绕障转向（转 {ctx.turn} 次）")
    check(ctx.turn <= 12, f"转向有上限（实得 {ctx.turn} 次，上限 12）")
    check(ok is False, "没成功时返回 False")

    # 2) 正常走动 ⇒ 不该乱转
    ok, ctx = run_case("正常走动", sig_series=lambda i: [i] * 10, seconds=1.6,
                       box=((800, 300), (960, 500)))
    check(ctx.turn == 0, f"走得动时不转向（转 {ctx.turn} 次）")

    # 3) 出现 F 提示 ⇒ 只按一次并成功
    ok, ctx = run_case("出现F提示", sig_series=lambda i: [i] * 10, f_after=2, seconds=4.0,
                       box=((800, 300), (960, 500)))
    check(ok is True, "F 提示命中 ⇒ 返回成功")
    check(ctx.press == 1, f"只按一次 F（实得 {ctx.press}）")

    # 4) 阶段推进 ⇒ 立即成功
    ok, ctx = run_case("阶段推进", sig_series=lambda i: [i] * 10, stage_changes_after=2,
                       seconds=4.0, box=((800, 300), (960, 500)))
    check(ok is True, "阶段变化 ⇒ 返回成功")

    # 5) 没有目标框也要能走（不该崩）
    ok, ctx = run_case("无目标框", sig_series=lambda i: [i] * 10, seconds=1.0, box=None)
    check(ctx.walk >= 1, f"没有目标框时仍前进（走 {ctx.walk} 次）")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（分段接近 / 绕障转向 / F 门控 均正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
