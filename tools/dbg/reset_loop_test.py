"""闭环重置位置（`_reset_position_closed`）的离线回归。

作者 2026-11-28 17:1x 指出的两个问题，本测试逐条锁住：

1. **太慢** —— 旧版每步 `sleep(4)`/`sleep(7)`；新版靠**轮询界面变化**推进。
   断言：轮询间隔就是 `RESET_POLL`，且**没有任何 >0.5s 的睡眠**。
2. **不知道是否成功** —— 旧版点完就报成功；新版必须
   「暂离过 + 继续过 + 重新读到阶段行」三者都成立才返回 True。

状态机：每个界面只做对应的一件事
（in_run→ESC、pause→暂离、du_home→继续进度、terminal→F、unknown→ESC 试探≤6 次）。

⚠️ 测试要**假时钟**：真实现用 `RESET_ACTION_GAP=0.8s` 防连点，如果只把
`sleep` 桩成空操作，真实时间几乎不走 ⇒ 所有动作都会被间隙拦住，
测出来的是"什么都没做"（第一版就栽在这）。
"""

from __future__ import annotations

import sys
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


def main() -> int:
    import types

    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("闭环重置位置（快 + 有验证）离线回归")
    print("=" * 70)
    print(f"  RESET_POLL={R.RESET_POLL}s  RESET_ACTION_GAP={R.RESET_ACTION_GAP}s")
    check(R.RESET_POLL <= 0.25, "轮询间隔 ≤0.25s（靠轮询而不是固定 sleep）")

    import sr_od.app.div_uni.m7a_compat as compat_pkg
    saved_auto = compat_pkg.auto

    keys: list[str] = []
    clicks: list[str] = []
    sleeps: list[float] = []
    clock = {"t": 0.0}

    fake = types.SimpleNamespace(
        press_key=lambda k: keys.append(k),
        take_screenshot=lambda *a, **k: None,
        click_element_with_pos=lambda pos: None,
    )

    orig = (R._screen_kind, R._click_reset_button, R.time.sleep, R.time.monotonic)

    def install(schedule: list[tuple[float, str]]):
        """按**时间轴**给界面：``[(持续秒数, 界面名), ...]``。

        ⚠️ 不能按"每次询问消耗一个"来给：循环里每 0.18s 就问一次，
        5 个状态会被瞬间问完 ⇒ 之后永远停在最后一个状态（第一版就栽在这）。
        """
        keys.clear(); clicks.clear(); sleeps.clear()
        clock["t"] = 0.0
        spans = []
        acc = 0.0
        for dur, name in schedule:
            spans.append((acc, acc + dur, name))
            acc += dur
        total = acc

        def kind():
            t = clock["t"]
            for a, b, name in spans:
                if a <= t < b:
                    return name
            return schedule[-1][1] if schedule else "unknown"
        R._screen_kind = kind
        R._click_reset_button = lambda text, crop: (clicks.append(text) or True)
        R.time.monotonic = lambda: clock["t"]
        R.time.sleep = lambda s: (sleeps.append(round(s, 3)), clock.__setitem__("t", clock["t"] + s))
        compat_pkg.auto = fake
        return total

    try:
        # ① 正常路径：局内 → 暂停 → 离开 → 模式选择 → 回局内
        install([(1.0, "in_run"), (1.2, "pause"), (1.5, "unknown"), (1.5, "du_home"), (1.0, "unknown"), (2.0, "in_run")])
        ok, detail = R._reset_position_closed(timeout=20.0, want_stage=True)
        check(ok is True, f"正常路径 ⇒ 成功（实得 {ok}, {detail!r}）")
        check(keys and keys[0] == "esc", f"第一动作是 ESC（实得 {keys[:1]}）")
        check("暂离" in clicks, f"点了「暂离」（实得 {clicks}）")
        check("继续进度" in clicks, f"点了「继续进度」（实得 {clicks}）")
        check(not any(s > 0.5 for s in sleeps),
              f"没有任何 >0.5s 的睡眠（最长 {max(sleeps) if sleeps else 0:.2f}s）")
        check(clock["t"] <= 20.0, f"假时钟总耗时 {clock['t']:.1f}s ≤ 超时")

        # ② 一上来就是 in_run，但还没暂离/继续过 ⇒ 不许直接判成功
        install([(1.0, "in_run"), (1.2, "pause"), (1.5, "du_home"), (2.0, "in_run")])
        ok2, _ = R._reset_position_closed(timeout=20.0, want_stage=True)
        check(ok2 is True, f"首个 in_run 不被当成功，继续走完才成功（实得 {ok2}）")
        check("暂离" in clicks, "确实执行过暂离（不是空转）")

        # ③ 永远 unknown ⇒ 失败 + 原因 + ESC 不超过 6 次
        install([(30.0, "unknown")])
        ok3, d3 = R._reset_position_closed(timeout=3.0, want_stage=True)
        check(ok3 is False, f"永远 unknown ⇒ False（实得 {ok3}）")
        check("timeout" in d3, f"失败原因含 timeout（实得 {d3!r}）")
        check(len(keys) <= 6, f"unknown 下 ESC ≤6 次（实得 {len(keys)}）")

        # ④ pause 状态点的是按钮，不是狂按 ESC
        install([(1.2, "pause"), (1.5, "du_home"), (2.0, "in_run")])
        R._reset_position_closed(timeout=20.0, want_stage=True)
        check("暂离" in clicks, f"pause ⇒ 点「暂离」（clicks={clicks}）")
        check(keys.count("esc") <= 1, f"pause 下不狂按 ESC（esc={keys.count('esc')}）")

        # ④.5 **起始不在局内** ⇒ 一进到局内就算成功，不许再暂离（实机踩过）
        install([(1.2, "du_home"), (1.5, "unknown"), (2.0, "in_run")])
        ok45, _ = R._reset_position_closed(timeout=20.0, want_stage=True)
        check(ok45 is True, f"起始在模式选择 ⇒ 进局即成功（实得 {ok45}）")
        check("暂离" not in clicks, f"起始不在局内时不暂离（clicks={clicks}）")

        # ④.6 「开始游戏」只点一次（实机连点 5 次反复重开界面）
        install([(1.2, "du_home"), (6.0, "du_home")])
        R._reset_position_closed(timeout=6.0, want_stage=True)
        check(clicks.count("开始游戏") <= 1, f"开始游戏最多点 1 次（实得 {clicks.count('开始游戏')}）")

        # ④.7 过渡期（刚点完继续进度、正在加载）**不许按 ESC** —— 实机踩过：
        #      加载期按 ESC 会打开暂停面板，重置"成功"后界面却是 pause。
        install([(0.5, "du_home"), (5.0, "unknown"), (2.0, "in_run")])
        ok47, _ = R._reset_position_closed(timeout=20.0, want_stage=True)
        check(ok47 is True, f"过渡期直接进局 ⇒ 成功（实得 {ok47}）")
        check(keys.count("esc") == 0, f"过渡期没按 ESC（实得 {keys.count('esc')} 次）")

        # ⑤ 终端前用 F，而不是乱点
        install([(1.2, "terminal"), (1.5, "du_home"), (2.0, "in_run")])
        R._reset_position_closed(timeout=20.0, want_stage=True)
        check("f" in keys, f"terminal ⇒ 按 F（keys={keys}）")
    finally:
        (R._screen_kind, R._click_reset_button,
         R.time.sleep, R.time.monotonic) = orig
        compat_pkg.auto = saved_auto

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（轮询推进不靠 sleep、每步验证、失败有原因、各界面动作正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
