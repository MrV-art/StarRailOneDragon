"""按 F 的成功判据 + 重进前关面板（2026-11-25 19:0x 两个实机缺陷的回归）。

缺陷 1：``_press_f_series`` 把"阶段行消失"当成"交互成功"，但**面板弹出也会让阶段行消失**
        ⇒ 误报成功 ⇒ 之后一直空等（19:00 那轮 6 分钟全废）。
缺陷 2：停在事件面板里时，ESC 关不掉它 ⇒ 重进（暂离→入口）整条路径连试 3 次都失败
        ⇒ 12 分钟全废。修法：重进前先把能认出的面板点掉。

本测试全部打桩，不需要游戏。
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


class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def sleep(self, s):
        self.t += s

    def monotonic(self):
        return self.t

    def time(self):
        return self.t


def with_stubs(fn, **kw):
    """临时替换 runner 里的依赖，跑完恢复。"""
    from sr_od.app.div_uni.m7a_compat import auto as A
    from sr_od.app.div_uni.m7a_port import runner

    saved = {
        "time": runner.time,
        "_stage_key": runner._stage_key,
        "_stage_text": runner._stage_text,
        "_event_close_pos": runner._event_close_pos,
    }
    saved_auto = (A.press_key, A.click_element_with_pos, A.press_key_up)
    from sr_od.app.div_uni.m7a_compat import screen as S

    saved_screen = (S.is_in_run, S.current_screen)
    S.is_in_run = lambda *a, **k: kw.get("in_run", True)
    S.current_screen = lambda *a, **k: kw.get("cur_screen", "divergent_in_run")
    runner.time = kw.get("fake_time", FakeTime())
    runner._stage_key = kw["stage_key"]
    runner._stage_text = lambda: kw.get("stage_text", "")
    runner._event_close_pos = kw["close_pos"]
    events = kw.setdefault("events", [])
    A.press_key = lambda k: events.append(("press", k))
    A.click_element_with_pos = lambda p: events.append(("click", p))
    A.press_key_up = lambda k: events.append(("keyup", k))
    try:
        return fn()
    finally:
        runner.time = saved["time"]
        runner._stage_key = saved["_stage_key"]
        runner._stage_text = saved["_stage_text"]
        runner._event_close_pos = saved["_event_close_pos"]
        A.press_key, A.click_element_with_pos, A.press_key_up = saved_auto
        S.is_in_run, S.current_screen = saved_screen


def main() -> int:
    from sr_od.app.div_uni.m7a_port import runner

    print("=" * 66)
    print("按 F 判据 + 重进前关面板（离线，不需要游戏）")
    print("=" * 66)

    KEY0 = ("2", "13", "一", "铸造")

    # ---- 1) 按 F 后弹出事件面板 ⇒ 成功（且日志指明是面板）
    print("\n[1] 按 F 后弹出事件面板")
    ok = with_stubs(
        lambda: runner._press_f_series(KEY0),
        stage_key=lambda: KEY0, close_pos=lambda: (1860, 65),
    )
    check(ok is True, f"返回 True（实得 {ok}）")

    # ---- 2) 按 F 后阶段推进 ⇒ 成功
    print("\n[2] 按 F 后阶段推进")
    state = {"n": 0}

    def sk():
        state["n"] += 1
        return KEY0 if state["n"] <= 1 else ("3", "13", "一", "事件")

    ok = with_stubs(lambda: runner._press_f_series(KEY0), stage_key=sk, close_pos=lambda: None)
    check(ok is True, f"返回 True（实得 {ok}）")

    # ---- 3) 按 F 后什么都没有 ⇒ 必须返回 False（这是本次修的误报）
    print("\n[3] 按 F 后没有任何变化（回归：不能误报成功）")
    ok = with_stubs(lambda: runner._press_f_series(KEY0), stage_key=lambda: KEY0,
                    close_pos=lambda: None)
    check(ok is False, f"返回 False（实得 {ok}）")

    # ---- 4) 阶段行一直消失且没有面板（过场）⇒ 连续 2 次后才算成功
    print("\n[4] 阶段行持续消失、无面板（过场）")
    ok = with_stubs(lambda: runner._press_f_series(KEY0), stage_key=lambda: None,
                    close_pos=lambda: None)
    check(ok is True, f"返回 True（实得 {ok}）")

    # ---- 5) 重进前先点掉事件面板（顺序必须在 resume_to_mode_select 之前）
    print("\n[5] 重进前先关面板")
    from sr_od.app.div_uni.m7a_port import entry, runner as R

    events = []
    cand = {"n": 0}

    def close_pos():
        cand["n"] += 1
        return (1860, 65) if cand["n"] <= 1 else None

    saved = (entry.resume_to_mode_select, entry.navigate_to_mode_select)
    entry.resume_to_mode_select = lambda timeout=120.0: (events.append(("resume", None)), False)[1]
    entry.navigate_to_mode_select = lambda **kw: (events.append(("navigate", None)), False)[1]

    class FakeSelf:
        @staticmethod
        def has_stage_changed():
            return False

        @staticmethod
        def wait_stage_after_continue():
            return True

    try:
        with_stubs(lambda: R._our_re_enter(FakeSelf(), timeout=5.0),
                   stage_key=lambda: KEY0, close_pos=close_pos, events=events)
    finally:
        entry.resume_to_mode_select, entry.navigate_to_mode_select = saved

    clicks = [e for e in events if e[0] == "click"]
    check(len(clicks) == 1, f"重进前点了一次关闭按钮（实得 {len(clicks)}）")
    idx_click = next((i for i, e in enumerate(events) if e[0] == "click"), 10**6)
    idx_resume = next((i for i, e in enumerate(events) if e[0] == "resume"), 10**6)
    check(idx_click < idx_resume, "点面板发生在 resume_to_mode_select 之前")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（按 F 判据三分类正确 + 重进前会先关面板）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
