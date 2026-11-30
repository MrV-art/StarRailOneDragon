"""M7A 纯过区路线（`_exit_route_m7a` / `_walk_f_gated`）的离线回归。

## 为什么改成"不认门"
作者 2026-11-28 19:0x：「**门的位置都在前方**」。
实机同意的原因是这条路走不通：商店街区域有**猫形吉祥物海报（大圆眼 + 粉色）**和装饰门，
"两只白眼 + 粉色主体"仍会误检 —— 8 方向扫门 + 4 轮候选耗掉 6 分钟仍原地。

改成 M7A 的 `forward_until` 路线：**直走 + 见 F 就按 + 走不动抖动 + 不行转 90° 重来**。

## 本测试锁住（闭环纪律）
1. **只有阶段键真的变化**才算过区（`f_pressed` / 看到门 / 按过 F 都不算）；
2. `blocked` 会触发抖动脱困；
3. 最多跑 `rounds` 轮，轮间转 90°，超了返回 False（命名终态 `exhausted`）；
4. `_walk_f_gated` 的三种返回：`f_pressed` / `blocked` / `timeout`，且**按键必被释放**。
"""

from __future__ import annotations

import sys
import types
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
    import sr_od.app.div_uni.m7a_compat as compat_pkg
    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("M7A 纯过区路线回归（不认门：直走 + 见F就按 + 抖动 + 转90°）")
    print("=" * 70)

    class _D:
        def detect_events(self):
            return []

    # ★ 先抓住**真正的** _walk_f_gated：后面几种用例会把 R._walk_f_gated 换成桩，
    #   第 ⑤ 步要测真实现，必须用这个引用（第一版就是调到了桩，误得 timeout）。
    real_gated = R._walk_f_gated
    orig = (R._stage_key, R._walk_f_gated, R._unstick_jiggle,
            R._turn_camera, R.time.sleep, R._receipt)
    jigs = {"n": 0}
    turns: list[float] = []
    receipts: list[tuple] = []
    try:
        R.time.sleep = lambda *_: None
        R._receipt = lambda *a, **k: receipts.append(a)
        R._unstick_jiggle = lambda tries=3: (jigs.__setitem__("n", jigs["n"] + 1) or True)
        R._turn_camera = lambda ratio, duration=0.35: turns.append(round(ratio, 3))

        # ① 第一轮就过区：阶段键变化 ⇒ True，不抖动、不转向
        state = {"k": ("4", "13", "一", "首领")}
        R._stage_key = lambda: state["k"]

        def walk_ok(seconds, key0=None):
            state["k"] = ("5", "13", "一", "首领")
            return "f_pressed"

        R._walk_f_gated = walk_ok
        jigs["n"] = 0
        turns.clear()
        ok = R._exit_route_m7a(_D(), rounds=4, walk_seconds=1.0)
        check(ok is True, f"阶段键变化 ⇒ 过区成功（实得 {ok}）")
        check(jigs["n"] == 0 and turns == [], f"成功后不再抖动/转向（jig={jigs['n']}, turns={turns}）")

        # ② 按过 F 但阶段没变 ⇒ **不算成功**，继续下一轮（假成功防线）
        state["k"] = ("4", "13", "一", "首领")
        R._walk_f_gated = lambda seconds, key0=None: "f_pressed"
        turns.clear()
        jigs["n"] = 0
        ok2 = R._exit_route_m7a(_D(), rounds=3, walk_seconds=1.0)
        check(ok2 is False, f"按过 F 但阶段没变 ⇒ False（实得 {ok2}）")
        check(len(turns) == 2, f"3 轮之间转 2 次（实得 {len(turns)} 次）")
        if turns:
            check(abs(turns[0] - 0.75) < 1e-6, f"每轮转 90°（0.75 = 90/120，实得 {turns[0]}）")

        # ③ blocked ⇒ 触发抖动脱困
        state["k"] = ("4", "13", "一", "首领")
        R._walk_f_gated = lambda seconds, key0=None: "blocked"
        jigs["n"] = 0
        R._exit_route_m7a(_D(), rounds=2, walk_seconds=1.0)
        check(jigs["n"] == 2, f"每轮 blocked 都抖动一次（实得 {jigs['n']}）")

        # ④ 全部 timeout ⇒ exhausted 回执
        receipts.clear()
        state["k"] = ("4", "13", "一", "首领")
        R._walk_f_gated = lambda seconds, key0=None: "timeout"
        R._exit_route_m7a(_D(), rounds=2, walk_seconds=1.0)
        _kinds = [r[1] if len(r) > 1 else "" for r in receipts]
        check(any("exhausted" in str(r) for r in receipts),
              f"用尽时写 exhausted 回执（实得 {[str(x)[:40] for x in receipts]}）")

        # ④.9 _walk_f_gated 的按 F 顺序必须是 M7A 原文：松 W → F → S0.2 → F
        keys2: list[str] = []
        fake2 = types.SimpleNamespace(
            press_key=lambda k: keys2.append("key:" + k),
            press_key_down=lambda k: keys2.append("down:" + k),
            press_key_up=lambda k: keys2.append("up:" + k),
        )
        saved_auto2 = compat_pkg.auto
        orig2 = (R._f_prompt, R._prompt_label, R._screen_sig, R._sig_diff,
                 R._stage_key, R._strafe_checked)
        try:
            compat_pkg.auto = fake2
            calls = {"n": 0}

            def f_prompt_once():
                calls["n"] += 1
                return calls["n"] <= 1          # 第一次就命中 F 提示
            R._f_prompt = f_prompt_once
            R._prompt_label = lambda: "随意门"
            R._screen_sig = lambda: [0] * 880
            R._sig_diff = lambda a, b: 9.0
            R._strafe_checked = lambda *a, **k: True
            kk = ("4", "13", "一", "首领")
            R._stage_key = lambda: kk
            real_gated_2 = real_gated
            real_gated_2(2.0, kk)
            seq = [k for k in keys2 if k in ("key:f", "down:s", "up:s")]
            check("key:f" in seq and "down:s" in seq, f"按了 F 与 S（实得 {seq}）")
            if "key:f" in seq and "down:s" in seq:
                i_f = seq.index("key:f")
                i_s = seq.index("down:s")
                check(i_f < i_s, "先 F 后 S（M7A 顺序：F → S0.2 → F）")
            check(seq.count("key:f") >= 2, f"按了两次 F（实得 {seq.count('key:f')}）")
            check("down:shift" not in keys2, "全程没有按 shift（M7A forward_until 只按 W）")
        finally:
            compat_pkg.auto = saved_auto2
            (R._f_prompt, R._prompt_label, R._screen_sig, R._sig_diff,
             R._stage_key, R._strafe_checked) = orig2

        # ⑤ _walk_f_gated：按键必被释放（含 blocked 提前返回）
        keys: list[str] = []
        fake_auto = types.SimpleNamespace(
            press_key_down=lambda k: keys.append("down:" + k),
            press_key_up=lambda k: keys.append("up:" + k),
        )
        saved_auto = compat_pkg.auto
        orig_gated = (R._f_prompt, R._screen_sig, R._sig_diff, R._stage_key)
        try:
            compat_pkg.auto = fake_auto
            R._f_prompt = lambda: False
            R._screen_sig = lambda: [0] * 880
            R._sig_diff = lambda a, b: 0.0        # 永远不动 ⇒ blocked
            R._stage_key = lambda: ("4", "13", "一", "首领")
            res = real_gated(3.0, ("4", "13", "一", "首领"))
            check(res == "blocked", f"画面不动 ⇒ blocked（实得 {res}）")
            check(keys.count("down:w") == keys.count("up:w"),
                  f"w 按下/抬起配对（{keys.count('down:w')}/{keys.count('up:w')}）")
            # 新版只按 W（M7A 原文），finally 里仍会防御性 up:shift ⇒ 只要求"从没按下 shift"
            check(keys.count("down:shift") == 0,
                  f"从不按下 shift（实得 {keys.count('down:shift')} 次；up 防御性释放不计）")
        finally:
            compat_pkg.auto = saved_auto
            (R._f_prompt, R._screen_sig, R._sig_diff, R._stage_key) = orig_gated

        # ⑥ **标签闸门**：F 提示存在但标签是"马桶/游戏机/调试台" ⇒ 绝不按 F
        pressed = {"n": 0}
        keys.clear()
        saved2 = compat_pkg.auto
        orig2 = (R._f_prompt, R._prompt_label, R._press_f_series,
                 R._strafe_checked, R._screen_sig, R._sig_diff, R._stage_key)
        try:
            compat_pkg.auto = fake_auto
            R._f_prompt = lambda: True
            R._prompt_label = lambda: "马桶"
            R._press_f_series = lambda key0=None: (pressed.__setitem__("n", pressed["n"] + 1) or True)
            R._strafe_checked = lambda d="d", sec=0.35: True
            R._screen_sig = lambda: [0] * 880
            R._sig_diff = lambda a, b: 1.0
            R._stage_key = lambda: ("4", "13", "一", "首领")
            res6 = real_gated(0.8, ("4", "13", "一", "首领"))
            check(pressed["n"] == 0, f"标签是马桶 ⇒ 一次都不按 F（实得按了 {pressed['n']} 次）")
            check(res6 in ("timeout", "blocked"), f"标签不对不算 f_pressed（实得 {res6}）")

            # ⑦ 标签是「随意门」⇒ 必须按
            pressed["n"] = 0
            R._prompt_label = lambda: "随意门"
            _res7 = real_gated(0.8, ("4", "13", "一", "首领"))
            check(pressed["n"] >= 1, f"标签是随意门 ⇒ 会按 F（实得 {pressed['n']} 次）")
        finally:
            compat_pkg.auto = saved2
            (R._f_prompt, R._prompt_label, R._press_f_series,
             R._strafe_checked, R._screen_sig, R._sig_diff, R._stage_key) = orig2
    finally:
        (R._stage_key, R._walk_f_gated, R._unstick_jiggle,
         R._turn_camera, R.time.sleep, R._receipt) = orig

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（只有阶段变化才算过区、被挡抖动、轮间转90°、按键必释放）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
