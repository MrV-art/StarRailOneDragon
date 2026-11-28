"""「区域读不准就转 20° 复读」的离线回归（M7A `get_now_area` deep=0 行为）。

M7A 原码（`diver.py::get_now_area`）：

```python
res = self.get_text_type(area_text, ['事件','奖励',…,'位面'])
if (res == '位面' or res is None) and deep == 0:
    self.mouse_move(20)      # 转一下再看
    res = self.get_now_area(deep=1)
    self.mouse_move(-20)     # 转回去
```

那行区域文字是 3D 世界的贴图，视角偏一点就可能被遮挡/模糊 ⇒ 换角度重读一次能显著提高成功率。
本测试锁住三条：
1. 已读到合法区域 ⇒ **不转视角**（别白转）；
2. 读不到 ⇒ **转出去再转回来**（净转角为 0，不打乱朝向）；
3. 复读仍拿不到合法值 ⇒ 退回原值（不抛异常、不返回 None 给上层）。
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
    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("区域复读（转 20° 再读）离线回归")
    print("=" * 70)

    orig = (R._stage_key, R._turn_camera, R.time.sleep)
    turns: list[float] = []
    try:
        R.time.sleep = lambda *_: None
        R._turn_camera = lambda ratio, duration=0.35: turns.append(round(ratio, 4))

        # ① 已读到合法区域 ⇒ 不转
        turns.clear()
        R._stage_key = lambda: ("4", "13", "一", "首领")
        got = R._area_type_robust()
        check(got == "首领", f"合法区域直接返回（实得 {got!r}）")
        check(turns == [], f"不白转视角（实得 {turns}）")

        # ② 读不到 ⇒ 转出去+转回来（净 0）
        turns.clear()
        seq = iter([("4", "13", "一", "未知"), ("4", "13", "一", "事件"), ("4", "13", "一", "事件")])
        R._stage_key = lambda: next(seq, ("4", "13", "一", "事件"))
        got = R._area_type_robust()
        check(got == "事件", f"复读拿到合法区域（实得 {got!r}）")
        check(len(turns) == 2, f"转两次（实得 {len(turns)} 次：{turns}）")
        if len(turns) == 2:
            check(abs(turns[0] + turns[1]) < 1e-6,
                  f"一次转出一次转回，净转角=0（实得 {turns[0]} + {turns[1]}）")

        # ③ 复读仍读不到 ⇒ 退回原值
        turns.clear()
        seq2 = iter([("4", "13", "一", "未知"), ("4", "13", "一", "未知")])
        R._stage_key = lambda: next(seq2, ("4", "13", "一", "未知"))
        got = R._area_type_robust()
        check(got == "未知", f"复读无效 ⇒ 退回原值（实得 {got!r}）")

        # ④ 阶段行完全读不到（None）⇒ 不抛异常
        turns.clear()
        R._stage_key = lambda: None
        try:
            got = R._area_type_robust()
            check(got == "", f"阶段行 None ⇒ 返回空串（实得 {got!r}）")
        except Exception as exc:             # noqa: BLE001
            check(False, f"阶段行 None 时抛了异常：{type(exc).__name__}: {exc}")
    finally:
        R._stage_key, R._turn_camera, R.time.sleep = orig

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（合法不转、无效复读一次、净转角 0、读不到不崩）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
