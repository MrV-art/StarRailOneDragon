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

    calls = {"walk_into_door": 0, "turn": 0, "sweep": 0, "walk_f": 0}
    orig = {n: getattr(runner, n) for n in
            ("_walk_into_door", "_turn_camera", "_long_sweep", "_walk_until_f_or_stage",
             "_dismiss_panels", "_door_box", "_stage_key")}

    runner._door_box = lambda _self: ((800, 300), (964, 514))   # 固定门候选
    runner._stage_key = lambda: ("2", "13", "一", "铸造")
    runner._walk_into_door = lambda _self, _k: (calls.__setitem__("walk_into_door",
                                                                calls["walk_into_door"] + 1) or False)
    runner._walk_until_f_or_stage = lambda _self, **kw: (calls.__setitem__("walk_f",
                                                                         calls["walk_f"] + 1) or False)
    runner._dismiss_panels = lambda _self, **kw: False
    runner._turn_camera = lambda dx: calls.__setitem__("turn", calls["turn"] + 1)
    runner._long_sweep = lambda _self, **kw: (calls.__setitem__("sweep", calls["sweep"] + 1) or False)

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
    check(calls["walk_into_door"] == 1,
          f"没看到事件框时去接近门候选一次（实得 {calls['walk_into_door']} 次）")
    check(calls["turn"] >= 2, f"失败后转开换方向（转镜头 {calls['turn']} 次）")
    check(calls["sweep"] == 1, f"3 轮都没成才长距扫场（实得 {calls['sweep']} 次）")
    check(calls["walk_f"] == 0, f"没有事件框时不该盲走查 F（实得 {calls['walk_f']} 次）")

    # ---- 冷却语义（按门指纹）：同一扇 120 秒 / 任意门 30 秒 ----
    FP = (int((800 + 964) // 2 // 60), int((964 - 800) // 60), int((514 - 300) // 60))
    print(f"  门指纹 = {FP}")

    def run_once(du_obj, label):
        c = {"walk_into_door": 0}
        keep_w = runner._walk_into_door
        keep_b = runner._door_box
        keep_t = runner._turn_camera
        keep_s = runner._long_sweep
        runner._walk_into_door = lambda _s, _k: (c.__setitem__("walk_into_door",
                                                              c["walk_into_door"] + 1) or False)
        # 假 DU 没有 detect_random_door ⇒ 必须打桩门框，否则真实 _door_box 抛异常返回 None
        runner._door_box = lambda _s: ((800, 300), (964, 514))
        runner._turn_camera = lambda dx: None
        runner._long_sweep = lambda _s, **kw: False
        try:
            runner._our_event_stage(du_obj)
        finally:
            runner._walk_into_door = keep_w
            runner._door_box = keep_b
            runner._turn_camera = keep_t
            runner._long_sweep = keep_s
        print(f"  {label}: 接近次数={c['walk_into_door']}")
        return c["walk_into_door"]

    class DU2:
        def detect_events(self):
            return []

    # (a) 同一扇门刚试过（指纹记录里有） ⇒ 不试
    a = DU2()
    a._door_try_at = time.monotonic() - 40
    a._door_bl = {FP: time.monotonic()}
    check(run_once(a, "(a) 同一扇门 120s 冷却") == 0, "同一扇门在 120 秒内不再冲")

    # (b) 换了一扇门（指纹空），且离上次尝试超过 30 秒 ⇒ 应该试
    b = DU2()
    b._door_try_at = time.monotonic() - 40
    b._door_bl = {}
    check(run_once(b, "(b) 新门 + 30s 已过") == 1, "换掉门后可再次尝试")

    # (c) 任意门 30 秒节流：刚试过别的门 ⇒ 也不试
    c = DU2()
    c._door_try_at = time.monotonic() - 5
    c._door_bl = {}
    check(run_once(c, "(c) 任意门 30s 节流") == 0, "刚试过任意门，30 秒内不再试")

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
