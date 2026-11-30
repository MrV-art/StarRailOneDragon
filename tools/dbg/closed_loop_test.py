"""闭环动作设施（`_verified_action` / `_walk_checked` / `_click_verified`）回归。

作者 2026-11-28 要求：**操作必须闭环**（例：按 F 要验证它真的触发了）。
这里锁住"闭环"的四条语义，任何退化都会红：

1. `do` 只调一次、`verify` 立刻通过 ⇒ ok=True 且 tries=1；
2. `verify` 前两次失败、第三次成功 ⇒ **不重试 do**（一次动作内验 3 遍即通过）；
3. `verify` 始终失败 ⇒ 按 `tries` 次数重试 `do`，最终 ok=False 且写了失败决策；
4. `_walk_checked` 在"画面没变化"的帧上返回 False（说"被挡了"），
   在"画面有变化"时返回 True；
5. `do` 抛异常不会打断流程（记 once 后继续验）。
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
    print("闭环动作设施回归")
    print("=" * 70)

    # ① 一次动过一次验过
    calls = {"do": 0}

    def do1(_i):
        calls["do"] += 1

    res = R._verified_action("t1", do1, lambda: (True, "立刻成功"), tries=2, interval=0.01)
    check(res["ok"] and res["tries"] == 1 and calls["do"] == 1,
          f"一次动作一次验证即成功（do={calls['do']}, tries={res['tries']}）")

    # ② do 只调一次，verify 第 3 遍才通过
    calls2 = {"do": 0, "verify": 0}

    def do2(_i):
        calls2["do"] += 1

    def verify2():
        calls2["verify"] += 1
        return (calls2["verify"] >= 3, f"第{calls2['verify']}遍")

    res2 = R._verified_action("t2", do2, verify2, tries=3, interval=0.01)
    check(res2["ok"] and calls2["do"] == 1 and res2["tries"] == 1,
          f"验证内成功不重复动作（do={calls2['do']}, tries={res2['tries']}, verify={calls2['verify']}）")

    # ③ 一直不生效 ⇒ 重试 do，最终失败
    calls3 = {"do": 0}

    def do3(_i):
        calls3["do"] += 1

    res3 = R._verified_action("t3", do3, lambda: (False, "无变化"), tries=2, interval=0.01)
    check((not res3["ok"]) and calls3["do"] == 2,
          f"始终无效 ⇒ 重试 2 次且最终 False（do={calls3['do']}, ok={res3['ok']}）")

    # ④ do 抛异常不打断
    calls4 = {"do": 0}

    def do4(_i):
        calls4["do"] += 1
        raise RuntimeError("boom")

    res4 = R._verified_action("t4", do4, lambda: (False, "x"), tries=1, interval=0.01)
    check(calls4["do"] == 1 and res4["ok"] is False,
          f"do 抛异常被吞且仍走完验证（do={calls4['do']}, ok={res4['ok']}）")

    # ⑤ _walk_checked：画面不变 ⇒ False
    #    ★ 2026-11-28 16:1x：_walk_checked 现在会**再叠一层相位相关**判据（见 frame_shift_test.py）。
    #      本用例专测"整屏指纹差"这条老路径，所以把相位通道显式关掉（_frame_grab → None）。
    orig_sig = R._screen_sig
    orig_grab = R._frame_grab
    _orig_pd = R.auto_press_down if hasattr(R, "auto_press_down") else None
    try:
        R._frame_grab = lambda: None
        R._screen_sig = lambda: [0] * 880
        # 桩：按键调用不真的发（_walk_checked 用 auto.press_key_down，这里替换 auto）
        class _FakeAuto:
            def press_key_down(self, *_a, **_k):
                return None

            def press_key_up(self, *_a, **_k):
                return None

        import types

        mod = sys.modules["sr_od.app.div_uni.m7a_compat.automation"]
        saved_auto = mod.auto
        mod.auto = _FakeAuto()
        try:
            still = R._walk_checked(0.05, sprint=False)
            # 画面"有变化"
            seq = iter([[0] * 880, [200] * 880])
            R._screen_sig = lambda: next(seq, [200] * 880)
            moved = R._walk_checked(0.05, sprint=False)
            check(still is False, f"画面无变化 ⇒ 判被挡（实得 {still}）")
            check(moved is True, f"画面有变化 ⇒ 判移动（实得 {moved}）")
        finally:
            mod.auto = saved_auto
    finally:
        R._screen_sig = orig_sig
        R._frame_grab = orig_grab

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（动作-验证-重试 语义正确，走动判定可闭环）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
