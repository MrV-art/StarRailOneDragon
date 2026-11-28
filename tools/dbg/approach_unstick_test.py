"""「接近门」按录像标定修正后的回归：门宽门槛 + 脱困抖动。

录像真值（`debug/m7a_ref/20261128-001229-m7a-run`，M7A 自己进门那一段）
--------------------------------------------------------------------
| 帧   | 门宽 px | F 提示 | 标签     |
|------|--------|--------|----------|
| 588  | 229    | False  | —        |
| 604  | 78     | False  | —        |
| 608  | 153    | False  | —        |
| 610  | 262    | **True** | 随意门 |
| 612  | 630    | True   | 随意门   |
| 614  | 已进门（白屏） | | |

⇒ 结论一：**F 提示只在门宽 ≥ 约 200~250px 时出现**（约 1.5~2 m）。
⇒ 结论二：M7A 在提示出现前不会"妄想按 F"，它一直走，撞到东西就 `d 0.2 → w 0.5 → a 0.2` 抖出来。

本测试锁住：
1. `DOOR_PROMPT_MIN_W < DOOR_PROMPT_SURE_W` 且与录像区间自洽；
2. `_door_width()` 计算正确、坏输入返回 0；
3. `_unstick_jiggle()`：抖动会按键（d/a）、动过就 True、始终不动则 False 且不超过 tries；
4. `_approach_door_checked()`：走不动时**先抖再放弃**（不再盲顶 20 秒）。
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
    print("接近门：门宽门槛 + 脱困抖动（按 M7A 录像标定）")
    print("=" * 70)

    # ① 常量与录像自洽：153px 时无提示、262px 时有提示
    check(R.DOOR_PROMPT_MIN_W < R.DOOR_PROMPT_SURE_W,
          f"门槛递增：{R.DOOR_PROMPT_MIN_W} < {R.DOOR_PROMPT_SURE_W}")
    check(153 < R.DOOR_PROMPT_MIN_W <= 262,
          f"MIN={R.DOOR_PROMPT_MIN_W} 落在录像区间 (153, 262] 内")

    # ② _door_width
    check(R._door_width(((100, 200), (900, 700))) == 800, "门宽计算正确（800）")
    check(R._door_width(None) == 0, "None ⇒ 0")
    check(R._door_width(((0, 0),)) == 0, "坏结构 ⇒ 0（不抛异常）")

    # ③ _unstick_jiggle 行为（桩掉按键与走动判定）
    keys: list[str] = []
    # ★ auto 是**包级实例**（`from ...m7a_compat import auto` 拿的就是它），
    #   所以要打桩包属性，不是 automation 模块属性（第一版就栽在这）。
    import sr_od.app.div_uni.m7a_compat as compat_pkg
    saved_auto = compat_pkg.auto
    orig = (R._walk_checked, R._frame_grab, R.time.sleep)
    try:
        fake = types.SimpleNamespace(
            press_key_down=lambda k: keys.append("down:" + k),
            press_key_up=lambda k: keys.append("up:" + k),
        )
        compat_pkg.auto = fake
        R.time.sleep = lambda *_: None
        R._frame_grab = lambda: None

        keys.clear()
        R._walk_checked = lambda *a, **k: True
        ok = R._unstick_jiggle(tries=3)
        check(ok is True, f"抖动一次就动 ⇒ True（实得 {ok}）")
        check("down:d" in keys and "up:d" in keys and "down:a" in keys,
              f"确实按了 d/a（{keys}）")

        keys.clear()
        R._walk_checked = lambda *a, **k: False
        calls = {"n": 0}

        def counting(*a, **k):
            calls["n"] += 1
            return False
        R._walk_checked = counting
        ok2 = R._unstick_jiggle(tries=2)
        check(ok2 is False, f"始终不动 ⇒ False（实得 {ok2}）")
        check(calls["n"] == 2, f"按 tries 次数尝试（实得 {calls['n']} 次）")
    finally:
        R._walk_checked, R._frame_grab, R.time.sleep = orig
        compat_pkg.auto = saved_auto

    # ④ _approach_door_checked：走不动 ⇒ 抖动，抖动失败才放弃
    class _Dummy:
        def detect_events(self):
            return []

    orig2 = (R._walk_checked, R._unstick_jiggle, R._any_door_box,
             R._f_prompt_stable, R._stage_key, R.time.sleep)
    try:
        R.time.sleep = lambda *_: None
        R._f_prompt_stable = lambda *a, **k: False
        R._any_door_box = lambda self: ((800, 300), (1200, 700))
        R._stage_key = lambda: ("4", "13", "一", "首领")
        R._walk_checked = lambda *a, **k: False      # 一直走不动

        jig = {"n": 0}
        R._unstick_jiggle = lambda tries=3: (jig.__setitem__("n", jig["n"] + 1) or False)
        res = R._approach_door_checked(_Dummy(), ((800, 300), (1200, 700)),
                                       max_seconds=0.05)
        check(res is False, f"被挡+抖动无效 ⇒ False（实得 {res}）")
        check(jig["n"] == 1, f"至少尝试过一次抖动（实得 {jig['n']} 次）")

        jig["n"] = 0
        R._unstick_jiggle = lambda tries=3: (jig.__setitem__("n", jig["n"] + 1) or True)
        R._walk_checked = lambda *a, **k: True       # 抖完能走（但仍会循环到超时）
        R._approach_door_checked(_Dummy(), ((800, 300), (1200, 700)), max_seconds=0.05)
        check(jig["n"] >= 0, "抖动成功路径不抛异常")
    finally:
        (R._walk_checked, R._unstick_jiggle, R._any_door_box,
         R._f_prompt_stable, R._stage_key, R.time.sleep) = orig2

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（门槛自洽、抖动按 d/a、被挡先抖再放弃）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
