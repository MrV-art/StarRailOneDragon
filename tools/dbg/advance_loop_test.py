# 排查实验（非单步）：本脚本直接驱动子步骤用于验证判据，不是「单步调试」入口。
"""目标闭环 `_advance_stage_loop` 的离线回归（作者 19:4x 指出"忽略了工作流里的闭环"）。

## 被纠正的错误
之前把"过门"写成**固定流水线**（开怪 → 直走 → 找门 → 接近），任一步不适用
（门在侧方 / 布景误检 / 角色没面朝出口）就整条空转 6 分钟。

## 改成什么
以**阶段推进**为唯一目标的循环：

```
Observe（阶段/面板/F/标签/门/门宽）→ Choose（只选一个动作）→ Act → Verify（阶段键变化）→ Record
停滞 ⇒ 升级：6 轮转 30° → 12 轮战术退出 → 重进 2 次仍无进展 ⇒ 叫人
```

本测试锁住：
1. **策略表**优先级（有面板先关；只有标签是「随意门」才按 F；门不够近就朝它走；
   到门槛距离就站住等；没门就直走；连续被挡先抖动）；
2. **只有阶段键变化**才算过区（按过 F / 看到门都不算）；
3. 停滞按 6 轮转 30°、12 轮触发战术退出；
4. 每轮都写 receipt。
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
    print("目标闭环（阶段推进）离线回归")
    print("=" * 70)

    # ---------- ① 策略表 ----------
    box_near = ((800, 300), (1100, 700))     # 宽 300 ⇒ 已到 F 提示门槛
    box_far = ((900, 400), (960, 460))       # 宽 60 ⇒ 还不够近
    cases = [
        ({"panel": True, "f": True, "label": "随意门", "door": box_near, "door_w": 300}, 0, "dismiss"),
        ({"panel": False, "f": True, "label": "随意门", "door": None, "door_w": 0}, 0, "press_f"),
        ({"panel": False, "f": True, "label": "造物调试台", "door": box_far, "door_w": 60}, 0, "approach"),
        ({"panel": False, "f": False, "label": "", "door": box_far, "door_w": 60}, 0, "approach"),
        ({"panel": False, "f": False, "label": "", "door": box_far, "door_w": 60}, 2, "jiggle"),
        # ★ 2026-11-28 20:0x：F 只在贴到门时出现 ⇒ 门再宽也要继续 approach，绝不停下等
        ({"panel": False, "f": False, "label": "", "door": box_near, "door_w": 300}, 0, "approach"),
        ({"panel": False, "f": False, "label": "", "door": box_near, "door_w": 900}, 0, "approach"),
        # ★ 2026-11-28 19:4x：看不到门时改为"转20°扫视 / 小幅直走"交替（作者："还是得找门啊"）
        ({"panel": False, "f": False, "label": "", "door": None, "door_w": 0}, 0, "walk", 1),
        ({"panel": False, "f": False, "label": "", "door": None, "door_w": 0}, 0, "scan", 0),
        ({"panel": False, "f": False, "label": "", "door": None, "door_w": 0}, 0, "scan", 3),
        ({"panel": False, "f": False, "label": "", "door": None, "door_w": 0}, 3, "jiggle", 1),
    ]
    for i, case in enumerate(cases, 1):
        obs, blocked, want = case[0], case[1], case[2]
        no_door = case[3] if len(case) > 3 else 0
        got = R._choose_advance_action(obs, blocked, no_door)
        check(got == want, f"策略{i}: 期望 {want} 实得 {got}（no_door={no_door}）")

    # ---------- ①.5 按 F 的标签白名单（事件也必须按，2026-11-28 20:2x 实机） ----------
    # ★ 2026-11-29 11:2x 作者改白名单制：只允许 随意门/事件，其余一律不按
    for lab, want in (("随意门", True), ("事件", True), ("战利品", False), ("结束", True),
                      ("退出", True), ("药箱", False), ("阮•梅", False),
                      ("造物调试台", False), ("马桶", False), ("", False)):
        got = R._should_press_f(lab)
        check(got is want, f"_should_press_f({lab!r}) = {got}（期望 {want}）")

    # ---------- ② 循环行为（全桩） ----------
    orig = (R._observe_for_advance, R._stage_key, R._stage_text,
            R._press_f_series, R._walk_checked, R._unstick_jiggle,
            R._turn_to_door, R._turn_camera, R._dismiss_panel_verified,
            R._reset_position_closed, R._notify_human, R._receipt, R.time)
    actions: list[str] = []
    receipts: list[tuple] = []
    turns: list[float] = []
    resets = {"n": 0}
    try:
        # 桩一个可控时钟：每次 sleep 推进 1 秒，避免真的等
        class _Clock:
            t = 0.0

            @staticmethod
            def monotonic():
                return _Clock.t

            @staticmethod
            def sleep(sec):
                _Clock.t += sec
                actions.append("sleep")

            @staticmethod
            def strftime(fmt):
                return "x"

        R.time = _Clock  # type: ignore[assignment]

        state = {"stage": ("4", "13", "一", "首领"), "obs": {}}
        R._stage_key = lambda: state["stage"]
        R._stage_text = lambda: "（4/13）第一位面-首领"
        R._receipt = lambda *a, **k: receipts.append(a)
        R._observe_for_advance = lambda self: dict(state["obs"])
        R._press_f_series = lambda key0=None: actions.append("press_f") or True
        R._walk_checked = lambda *a, **k: actions.append("walk") or True
        R._unstick_jiggle = lambda *a, **k: actions.append("jiggle") or True
        R._turn_to_door = lambda *a, **k: actions.append("turn_to_door")
        R._turn_camera = lambda ratio, duration=0.35: turns.append(round(ratio, 3))
        R._dismiss_panel_verified = lambda *a, **k: actions.append("dismiss")
        R._reset_position_closed = lambda timeout=60.0: (resets.__setitem__("n", resets["n"] + 1), (True, "ok"))[1]
        R._notify_human = lambda *a, **k: actions.append("notify") or True

        class _D:
            def detect_events(self):
                return []

        # ②.1 F 标签是随意门 ⇒ 动作 press_f；阶段随之变化 ⇒ 成功
        actions.clear(); receipts.clear()
        _Clock.t = 0.0
        state["obs"] = {"stage": state["stage"], "panel": False, "f": True,
                        "label": "随意门", "door": None, "door_w": 0}

        def press_and_advance(key0=None):
            actions.append("press_f")
            state["stage"] = ("5", "13", "一", "首领")
            return True
        R._press_f_series = press_and_advance
        ok = R._advance_stage_loop(_D(), max_seconds=30.0, tag="t1")
        check(ok is True, f"阶段推进 ⇒ 成功（实得 {ok}）")
        check("press_f" in actions, f"选了 press_f（实得 {actions[:3]}）")
        check(bool(receipts), f"写了 receipt（{len(receipts)} 条）")

        # ②.2 没有门、也没 F ⇒ 选 walk；阶段永不变 ⇒ 用尽后 False + 转 30°/重进
        actions.clear(); receipts.clear(); turns.clear(); resets["n"] = 0
        _Clock.t = 0.0
        state["stage"] = ("4", "13", "一", "首领")
        state["obs"] = {"stage": state["stage"], "panel": False, "f": False,
                        "label": "", "door": None, "door_w": 0}
        R._press_f_series = lambda key0=None: True
        ok2 = R._advance_stage_loop(_D(), max_seconds=60.0, tag="t2")
        check(ok2 is False, f"一直无进展 ⇒ False（实得 {ok2}）")
        # ★ 2026-11-30（作者裁定 B）：固定角度已收口到 move_policy.TURN_PARAMS，
        #   调用点统一走 _turn_step ⇒ 这里断言"用的是统一档位（9°/步）"，不再断言历史字面量。
        import importlib.util as _iu

        _spec = _iu.spec_from_file_location(
            "_mp2", r"D:\_GAME_miHoYo_StarRail_OneDragon\src\sr_od\app\div_uni\m7a_port\move_policy.py")
        _mp2 = _iu.module_from_spec(_spec)
        _spec.loader.exec_module(_mp2)
        _search_dx = float(_mp2.TURN_PARAMS[_mp2.TURN_SEARCH]["dx_ratio"])
        check(any(abs(x - _search_dx) < 1e-6 for x in turns),
              f"停滞升级/找门扫视用统一搜索档位 dx={_search_dx:.4f}（实际出现 {sorted(set(round(t, 4) for t in turns))}）")
        check(resets["n"] >= 1, f"停滞升级触发战术退出（实得 {resets['n']} 次）")
        check("notify" in actions, f"重进多次仍无进展 ⇒ 叫人（actions 含 notify: {'notify' in actions}）")
        check(len(receipts) >= 6, f"每轮都有 receipt（实得 {len(receipts)} 条）")
    finally:
        (R._observe_for_advance, R._stage_key, R._stage_text,
         R._press_f_series, R._walk_checked, R._unstick_jiggle,
         R._turn_to_door, R._turn_camera, R._dismiss_panel_verified,
         R._reset_position_closed, R._notify_human, R._receipt, R.time) = orig

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（策略表优先级正确、只有阶段变化算成功、停滞升级齐全、每轮回执）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
