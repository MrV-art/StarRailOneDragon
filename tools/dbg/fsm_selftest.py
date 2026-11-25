"""M2 离线自测：状态机转移 + 卡住诊断（**不需要游戏**）。

覆盖 M2 验收：卡住时能自报「卡在哪个状态、因为哪个判据不满足」。
用假时钟推进，避免真睡眠。

用法::

    python tools\\dbg\\fsm_selftest.py
退出码 0 = 全过。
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

from sr_od.app.div_uni.m7a_port import fsm  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}" if cond else f"  [FAIL] {msg}")
    if not cond:
        FAILS.append(msg)


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def tick(self, dt: float) -> float:
        self.t += dt
        return self.t


def obs(clk: Clock, **kw) -> fsm.Obs:
    kw.setdefault("now", clk.t)
    return fsm.Obs(**kw)


# ---------------------------------------------------------------------------
def test_happy_path() -> None:
    print("\n[1] 正常流程的状态转移")
    clk = Clock()
    logs: list[str] = []
    m = fsm.Machine(log_fn=logs.append)
    seq = [
        dict(world=fsm.WORLD_LAUNCHER, action="等点击进入"),
        dict(world=fsm.WORLD_LOBBY, action="大厅"),
        dict(world=fsm.WORLD_MODE_SELECT, action="模式选择"),
        dict(world=fsm.WORLD_IN_RUN, stage_key=("1", "13", "一", "战斗"),
             stage_text="(1/13)第一位面-战斗", action="进区"),
        dict(world=fsm.WORLD_IN_RUN, stage_key=("1", "13", "一", "战斗"),
             stage_text="(1/13)第一位面-战斗", enemy=True, action="看到敌人"),
        dict(world=fsm.WORLD_IN_RUN, panel="选择祝福",
             stage_text="(1/13)第一位面-战斗", action="选祝福"),
        dict(world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
             stage_text="(2/13)第一位面-铸造", door_ok=True, action="到铸造区"),
        dict(world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
             stage_text="(2/13)第一位面-铸造", door_ok=True, f_prompt=True, action="F 提示出现"),
    ]
    for i, kw in enumerate(seq):
        clk.tick(3)
        m.update(obs(clk, **kw))
    got = [(r["to"][0], r["to"][1]) for r in m.transitions]
    want = [
        (fsm.WORLD_LAUNCHER, fsm.TASK_IDLE),
        (fsm.WORLD_LOBBY, fsm.TASK_IDLE),
        (fsm.WORLD_MODE_SELECT, fsm.TASK_IDLE),
        (fsm.WORLD_IN_RUN, fsm.TASK_FIGHTING),      # 站点含「战斗」⇒ FIGHTING
        (fsm.WORLD_IN_RUN, fsm.TASK_PANEL),         # 面板优先
        (fsm.WORLD_IN_RUN, fsm.TASK_HUNTING_DOOR),  # 铸造 + 有门框
        (fsm.WORLD_IN_RUN, fsm.TASK_APPROACHING_DOOR),  # F 提示 ⇒ 接近门
    ]
    # 第 5 条（看到敌人）与第 4 条状态相同 ⇒ 不产生转移
    print(f"   实际转移：{[f'{a}/{b}' for a, b in got]}")
    check(got == want, f"转移序列符合预期（{len(want)} 次）")
    check(any("状态" in line for line in logs), f"转移有日志（{len(logs)} 条）")


def test_stuck_decorative_door() -> None:
    print("\n[2] 卡住诊断：有门框但无 F 提示（装饰门场景）")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                 stage_text="(2/13)第一位面-铸造", door_ok=True, door_size=(606, 817),
                 action="走到装饰门跟前"))
    rep = m.stuck(now=clk.t + 60)
    check(rep is None, "未超时（60 秒 < 150 秒）不报")
    rep = m.stuck(now=clk.t + 160)
    check(rep is not None, "超过 150 秒 ⇒ 产出诊断")
    if rep:
        print("   ---- 诊断原文 ----")
        for line in rep.text().splitlines():
            print("   " + line)
        check(rep.task == fsm.TASK_HUNTING_DOOR, f"状态=TASK_HUNTING_DOOR（实得 {rep.task}）")
        check(any("装饰门" in r for r in rep.reasons), "原因里提到「装饰门」")
        check(rep.evidence.get("door_size") == (606, 817), "证据里带门尺寸")
        check(rep.elapsed >= 160, f"耗时正确（{rep.elapsed:.0f}s）")
    check(m.stuck(now=clk.t + 200) is None, "同一段卡住只报一次")


def test_recovery_resets() -> None:
    print("\n[3] 恢复后能再次诊断")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                 stage_text="(2/13)第一位面-铸造", door_ok=True))
    check(m.stuck(now=clk.t + 160) is not None, "第一次卡住有诊断")
    # 阶段推进 ⇒ 视为恢复
    clk.tick(10)
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("3", "13", "一", "事件"),
                 stage_text="(3/13)第一位面-事件"))
    check(m.stuck(now=clk.t + 5) is None, "刚恢复时不报")
    check(m.stuck(now=clk.t + 200) is not None, "再次卡住能重新报")


def test_in_run_no_stage() -> None:
    print("\n[4] 局内看不到阶段行 ⇒ 原因指向阶段行/面板")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN_NO_STAGE, stage_text="", action="等待"))
    rep = m.stuck(now=clk.t + 95)
    check(rep is not None, "超过 90 秒 ⇒ 产出诊断")
    if rep:
        print("   ---- 诊断原文 ----")
        for line in rep.text().splitlines():
            print("   " + line)
        check(any("阶段行" in r for r in rep.reasons), "原因里提到「阶段行」")


def test_fighting_stuck() -> None:
    print("\n[5] 战斗态卡住 ⇒ 原因指向敌人/攻击")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("1", "13", "一", "战斗"),
                 stage_text="(1/13)第一位面-战斗", enemy=False, action="边走边打"))
    check(m.stuck(now=clk.t + 200) is None, "战斗态上限 240 秒内不报")
    rep = m.stuck(now=clk.t + 250)
    check(rep is not None, "超过 240 秒 ⇒ 产出诊断")
    if rep:
        check(any("敌人" in r for r in rep.reasons), "原因里提到「敌人」")


def test_limits_are_per_state() -> None:
    print("\n[6] 各状态时限互相独立")
    m = fsm.Machine()
    check(m.limits[fsm.TASK_FIGHTING] == 240.0, "战斗 240 秒")
    check(m.limits[fsm.TASK_HUNTING_DOOR] == 150.0, "找门 150 秒")
    check(m.limits[fsm.WORLD_IN_RUN_NO_STAGE] == 90.0, "看不到阶段行 90 秒")
    m2 = fsm.Machine(limits={fsm.TASK_HUNTING_DOOR: 30.0})
    check(m2.limits[fsm.TASK_HUNTING_DOOR] == 30.0, "可覆盖单个状态时限")


def test_escalation() -> None:
    print("\n[7] 升级动作：诊断报出后 60 秒仍无变化 ⇒ 该强制恢复")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                 stage_text="(2/13)第一位面-铸造", door_ok=True, door_size=(596, 815)))
    check(not m.escalate(now=clk.t + 100), "还没诊断过 ⇒ 不升级")
    rep = m.stuck(now=clk.t + 160)
    check(rep is not None, "先产出诊断")
    check(not m.escalate(now=clk.t + 170), "刚报出 10 秒 ⇒ 还不升级（给恢复留时间）")
    check(m.escalate(now=clk.t + 225), "报出后 65 秒仍无变化 ⇒ 升级（该重进）")
    m.ack_escalation()
    check(not m.escalate(now=clk.t + 300), "ack 之后不重复升级")
    # 状态变化后：恢复诊断能力
    clk.tick(10)
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("3", "13", "一", "事件"),
                 stage_text="(3/13)第一位面-事件"))
    check(m.stuck(now=clk.t + 200) is not None, "换状态后能再次诊断")
    check(m.escalate(now=clk.t + 300), "也能再次升级")


def test_restart_clock() -> None:
    print("\n[8] 强制恢复后重新计时（避免「报了→重进→立刻再报」）")
    clk = Clock()
    m = fsm.Machine()
    m.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                 stage_text="(2/13)第一位面-铸造", door_ok=True))
    check(m.stuck(now=clk.t + 160) is not None, "先报一次卡住")
    check(m.escalate(now=clk.t + 230), "60 秒后该升级（此时还没 ack）")
    m.ack_escalation()                     # 升级动作执行后清标记（真实流程：escalate → ack）
    m.restart_clock(now=clk.t + 231)
    check(m.stuck(now=clk.t + 240) is None, "重新计时后 10 秒内不再报（关键：不能立刻重复）")
    check(m.recoveries == 1, f"恢复次数计数正确（{m.recoveries}）")
    check(m.stuck(now=clk.t + 231 + 160) is not None, "再过 150 秒才再报")
    # 同一 obs 重新喂也不该重置计时（只有 restart_clock / 状态变化才重置）
    m2 = fsm.Machine()
    m2.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                  stage_text="(2/13)第一位面-铸造"))
    t0 = m2.since
    m2.update(obs(clk, world=fsm.WORLD_IN_RUN, stage_key=("2", "13", "一", "铸造"),
                  stage_text="(2/13)第一位面-铸造"))
    check(m2.since == t0, "喂相同观测不会重置计时（否则永远报不出来）")


def main() -> int:
    print("=" * 66)
    print("M2 状态机离线自测（不需要游戏）")
    print("=" * 66)
    test_happy_path()
    test_stuck_decorative_door()
    test_recovery_resets()
    test_in_run_no_stage()
    test_fighting_stuck()
    test_limits_are_per_state()
    test_escalation()
    test_restart_clock()
    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（状态机与卡住诊断可用）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
