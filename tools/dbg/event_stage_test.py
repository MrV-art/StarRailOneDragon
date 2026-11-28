"""M3-A 离线自测：**事件区没看到事件框时，是否真的去接近门候选**、失败后是否冷却。

背景（2026-11-25 12:00~12:35 三轮实机）：铸造区 `detect_events()` 看不到「造物调试台」，
但同一画面里 YOLO 能看到门候选（596×815 的装饰门），旧逻辑只会"转 45° + 长距扫场"，
12 分钟原地打转。M3-A 让它在没有事件框时**真的去接近门候选**（F 提示是唯一闸门），
失败则判定装饰门、转开并进入 30 秒冷却。

本测试不需要游戏：注入一个"有门候选"的帧，把重活函数打成桩，断言调用行为。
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
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    import cv2

    print("=" * 66)
    print("M3-A 离线自测：事件区门候选接近 + 冷却（不需要游戏）")
    print("=" * 66)

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner

    # 注入一张"有门候选"的帧（r0015：门 164x214，无 F 提示）
    img = cv2.imread(str(HERE / "fixtures" / "4k_door_noF_r0015" / "frame.png"))
    check(img is not None, "注入帧存在（4k_door_noF_r0015）")
    if img is None:
        return 1
    auto._set_screenshot_for_test(img, pos=(0, 0))

    calls = {"walk_into_door": 0, "turn": 0, "sweep": 0, "walk_f": 0,
             "find_door": 0, "retreat": 0}
    orig = {n: getattr(runner, n) for n in
            ("_walk_into_door", "_turn_camera", "_long_sweep", "_walk_until_f_or_stage",
             "_dismiss_panels", "_door_box", "_stage_key", "_steer_until_f",
             "_interact_candidates")}

    runner._door_box = lambda _self: ((800, 300), (964, 514))   # 固定门候选
    runner._stage_key = lambda: ("2", "13", "一", "铸造")
    # ★ 2026-11-28 09:4x：门候选现在**先走闭环绕向**（_steer_until_f），失败才回落
    #   到 _walk_into_door。这里打桩成"绕向失败"，用来继续验证回落路径。
    # ★ 2026-11-28 09:5x：候选已合并 event∪door ⇒ 注入帧里那扇门会变成"候选"，
    #   流程会走 _approach_target（不再经过门候选分支）。本用例专测**没有候选**时的
    #   回落路径，所以把候选打空。
    runner._interact_candidates = lambda _self: []
    runner._steer_until_f = lambda _self, **kw: (calls.__setitem__("steer",
                                                                  calls.get("steer", 0) + 1) or False)
    runner._walk_into_door = lambda _self, _k: (calls.__setitem__("walk_into_door",
                                                                calls["walk_into_door"] + 1) or False)
    runner._walk_until_f_or_stage = lambda _self, **kw: (calls.__setitem__("walk_f",
                                                                         calls["walk_f"] + 1) or False)
    runner._dismiss_panels = lambda _self, **kw: False
    runner._turn_camera = lambda dx: calls.__setitem__("turn", calls["turn"] + 1)
    runner._long_sweep = lambda _self, **kw: (calls.__setitem__("sweep", calls["sweep"] + 1) or False)
    # ★ 2026-11-26：事件区新增"先环视找随意门 → 扫场 → 脱困"，测试要一并打桩
    runner._find_random_door = lambda _self, **kw: (calls.__setitem__(
        "find_door", calls["find_door"] + 1) or False)
    runner._retreat_to_entrance = lambda _self, **kw: (calls.__setitem__(
        "retreat", calls["retreat"] + 1) or False)

    class FakeDU:
        def detect_events(self):
            return []                        # 关键：看不到事件框（复现实机）

        _door_try_at = 0.0

    du = FakeDU()
    try:
        t0 = time.monotonic()
        runner._our_event_stage(du)
        spent = time.monotonic() - t0
    finally:
        for n, f in orig.items():
            setattr(runner, n, f)

    print(f"  用时 {spent:.2f}s   调用统计: {calls}")
    check(calls.get("steer", 0) >= 1,
          f"门候选先走闭环绕向（实得 {calls.get('steer', 0)} 次）")
    check(calls["walk_into_door"] == 1,
          f"绕向失败后回落去接近门候选一次（实得 {calls['walk_into_door']} 次）")
    check(calls["turn"] >= 2, f"失败后转开换方向（转镜头 {calls['turn']} 次）")
    check(calls["sweep"] == 1, f"3 轮都没成才长距扫场（实得 {calls['sweep']} 次）")
    check(calls["find_door"] >= 1, f"3 轮未成后先环视找「随意门」（实得 {calls['find_door']} 次）")
    check(calls["retreat"] >= 1, f"扫场失败后进入固定脱困（实得 {calls['retreat']} 次）")

    # ---- 冷却语义（门签名 + 容差近邻）：同一扇 300 秒 / 任意门 30 秒 ----
    SIG = (882, 164, 214)          # 固定门候选 ((800,300),(964,514)) 的签名
    print(f"  门签名 = {SIG}")

    def run_once(du_obj, label):
        c = {"walk_into_door": 0}
        keep = dict(walk=runner._walk_into_door, box=runner._door_box,
                    steer=runner._steer_until_f,
                    cand=runner._interact_candidates,
                    turn=runner._turn_camera, sweep=runner._long_sweep)
        runner._walk_into_door = lambda _s, _k: (c.__setitem__("walk_into_door",
                                                              c["walk_into_door"] + 1) or False)
        # 假 DU 没有 detect_random_door ⇒ 必须打桩门框，否则真实 _door_box 抛异常返回 None
        runner._door_box = lambda _s: ((800, 300), (964, 514))
        runner._steer_until_f = lambda _s, **kw: False
        runner._interact_candidates = lambda _s: []
        runner._turn_camera = lambda dx: None
        runner._long_sweep = lambda _s, **kw: False
        try:
            runner._our_event_stage(du_obj)
        finally:
            runner._walk_into_door = keep["walk"]
            runner._door_box = keep["box"]
            runner._steer_until_f = keep["steer"]
            runner._interact_candidates = keep["cand"]
            runner._turn_camera = keep["turn"]
            runner._long_sweep = keep["sweep"]
        print(f"  {label}: 接近次数={c['walk_into_door']}")
        return c["walk_into_door"]

    class DU2:
        def check_click_close(self, *a, **k):
            return False

        def check_title(self, *a, **k):
            return False

        def check_auto_battle(self, *a, **k):
            return False

        def detect_events(self):
            return []

    # (a) 同一扇门刚试过 ⇒ 不试
    a = DU2()
    a._door_try_at = time.monotonic() - 40
    a._door_bl_list = [(SIG, time.monotonic())]
    check(run_once(a, "(a) 同一扇门 300s 冷却") == 0, "同一扇门在 300 秒内不再冲")

    # (b) 抖动容差：签名略有差异（cx+8 / w-5 / h+6）仍应视为同一扇 ⇒ 不试
    b = DU2()
    b._door_try_at = time.monotonic() - 40
    b._door_bl_list = [((SIG[0] - 8, SIG[1] + 5, SIG[2] - 6), time.monotonic())]
    check(run_once(b, "(b) 签名抖动 ±8/±5/±6") == 0,
          "签名小幅抖动（实机 599/604 那种）仍算同一扇，冷却不被绕过")

    # (c) 换了一扇门（签名差很多）且离上次尝试超过 30 秒 ⇒ 应该试
    c2 = DU2()
    c2._door_try_at = time.monotonic() - 40
    c2._door_bl_list = [((SIG[0] - 700, SIG[1], SIG[2]), time.monotonic())]
    check(run_once(c2, "(c) 完全不同的门 + 30s 已过") == 1, "换掉门后可再次尝试")

    # (d) 任意门 30 秒节流：刚试过别的门 ⇒ 也不试
    d = DU2()
    d._door_try_at = time.monotonic() - 5
    d._door_bl_list = []
    check(run_once(d, "(d) 任意门 30s 节流") == 0, "刚试过任意门，30 秒内不再试")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（事件区会用门候选 + 冷却生效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
