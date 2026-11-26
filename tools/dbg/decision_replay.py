"""决策回放：把一次 session 的**决策链**读出来做结构与不变量检查。

为什么需要（2026-11-26 21:5x）
------------------------------
录了 35 个 session，却一条都没变成"可验证资产" —— 每次回归只能重跑实机。
而决策事件（``kind == "decision"``）已经把"在哪个门、依据什么、选了什么"结构化落盘了，
所以可以对**历史 session** 做断言，不需要游戏、不需要截图。

用法::

    python tools\\dbg\\decision_replay.py --session debug\\sessions\\20261126-204420-r12a
    python tools\\dbg\\decision_replay.py --session <dir> --record     # 生成期望（人工审核后生效）
    python tools\\dbg\\decision_replay.py --session <dir> --check      # 与期望比对（回归用）
    python tools\\dbg\\decision_replay.py --all                        # 扫全部 session（只看违规）

检查项（硬违规 ⇒ 退出码 1；软警告 ⇒ 只打印）
--------------------------------------------
* **I1 出门必须确认过标签**：``station_pick`` 之前 60 秒内必须有
  ``approach_door(label_ok)`` 或 ``find_door(ok=True)``。
  依据：作者要求"不要高频按 F"，出门前必须由「随意门」标签做闸门。
* **I2 台座前绝不许按 F**（硬）：任何 ``press_f`` 的 ``label`` 含「造物调试台/加权奇物」即违规。
  依据：那会开「选择加权奇物」面板，白跑一趟。
* **I3 press_f 必须有结果**（硬）：``phase=="press"`` 之后 15 秒内应有 ``phase=="result"``。
  否则说明判据路径漏了 return。
* **I4 找门失败必须跟进行动**（软）：``find_door(ok=False)`` 之后 90 秒内应出现
  ``door_candidate`` / ``gate`` / 阶段变化，否则是"空转"（这正是 3/13 那种情况）。
* **I5 事件页必须闭环**（软）：``gate=="gate" 且 which=="event_page"`` 之后 150 秒内应出现
  ``event_page(done=True)`` 或阶段变化。

产物
----
* ``<session>/expect_decisions.json``（``--record`` 时）：``{"gates": [...], "count": n, "reviewed": false}``

> ⚠️ ``--record`` 只把**当前**决策序列记下来当快照，**不等于正确**。
> 人工/代理审核后把 ``reviewed`` 改成 true，``--check`` 才会把它当基线（否则只提示"未审核"）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SESSIONS = PROJECT / "debug" / "sessions"
EXPECT_NAME = "expect_decisions.json"

#: 时间窗口（秒，用事件里的 rel）
WIN_PICK_AFTER_CONFIRM = 60.0
WIN_PRESS_RESULT = 15.0
WIN_DOOR_FOLLOWUP = 90.0
WIN_EVENT_CLOSE = 150.0

#: 台座类标签（出现即视为"不该按 F"）
CRAFT_WORDS = ("造物调试台", "加权奇物")


def load_decisions(session: Path) -> tuple[list[dict], list[dict]]:
    """读 session；返回 (全部事件, 决策事件)。"""
    ev = session / "events.jsonl"
    if not ev.is_file():
        return [], []
    events: list[dict] = []
    for line in ev.read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except Exception:                    # noqa: BLE001
            continue
    decisions = [e for e in events
                 if e.get("kind") == "decision" and isinstance(e.get("data"), dict)]
    return events, decisions


def _stage_changed_between(events: list[dict], t0: float, t1: float) -> bool:
    """窗口内**阶段号是否真的变了**（视为"有进展"）。

    ★ 2026-11-26 22:1x 修正：原来只要有 state 事件就算进展，但
      ``IN_RUN/FIGHTING ↔ IN_RUN_NO_STAGE`` 这种**状态名抖动**不是进展
      （实机里它在"看门失败"后反复跳，把 I4 警告淹掉了）。
      现在只认 ``data.stage`` 里出现**此前没见过的阶段串**。
    """
    seen_before: set[str] = set()
    for e in events:
        rel = e.get("rel")
        if not isinstance(rel, (int, float)) or rel >= t0:
            continue
        if e.get("kind") == "state":
            st = str((e.get("data") or {}).get("stage") or "").strip()
            if st:
                seen_before.add(st)
    for e in events:
        rel = e.get("rel")
        if not isinstance(rel, (int, float)) or not (t0 <= rel <= t1):
            continue
        if e.get("kind") != "state":
            continue
        st = str((e.get("data") or {}).get("stage") or "").strip()
        if st and st not in seen_before:
            return True
    return False


def check_invariants(events: list[dict], decisions: list[dict]) -> tuple[list[str], list[str]]:
    """返回 (硬违规, 软警告)。"""
    hard: list[str] = []
    soft: list[str] = []
    for i, d in enumerate(decisions):
        data = d.get("data") or {}
        gate = data.get("gate")
        rel = float(d.get("rel") or 0.0)

        # I1：出门前确认标签
        if gate == "station_pick":
            ok_before = any(
                (dd.get("data") or {}).get("gate") in ("approach_door", "find_door")
                and ((dd.get("data") or {}).get("result") == "label_ok"
                     or (dd.get("data") or {}).get("ok") is True)
                and WIN_PICK_AFTER_CONFIRM >= (rel - float(dd.get("rel") or 0.0)) >= 0
                for dd in decisions[:i]
            )
            if not ok_before:
                hard.append(f"[I1] t={rel:.1f}s 选站点卡前没有「随意门」标签确认"
                            f"（card={(data.get('card'))!r}）")

        # I2：台座前不许按 F
        if gate == "press_f":
            label = str(data.get("label") or "")
            if any(w in label for w in CRAFT_WORDS):
                hard.append(f"[I2] t={rel:.1f}s 在台座前按了 F（label={label!r}）")

        # I3：press 必须有 result
        if gate == "press_f" and data.get("phase") == "press":
            has_result = any(
                (dd.get("data") or {}).get("gate") == "press_f"
                and (dd.get("data") or {}).get("phase") == "result"
                and 0 <= float(dd.get("rel") or 0.0) - rel <= WIN_PRESS_RESULT
                for dd in decisions[i + 1:]
            )
            if not has_result:
                hard.append(f"[I3] t={rel:.1f}s 按了 F 但 {WIN_PRESS_RESULT:.0f}s 内没有结果事件")

        # I4：找门失败必须跟进行动（软）
        if gate == "find_door" and data.get("ok") is False:
            follow = any(
                (dd.get("data") or {}).get("gate") in ("door_candidate", "gate")
                and 0 <= float(dd.get("rel") or 0.0) - rel <= WIN_DOOR_FOLLOWUP
                for dd in decisions[i + 1:]
            )
            if not follow and not _stage_changed_between(events, rel, rel + WIN_DOOR_FOLLOWUP):
                soft.append(f"[I4] t={rel:.1f}s 环视没找到门，之后 {WIN_DOOR_FOLLOWUP:.0f}s 无任何跟进动作")

        # I5：事件页必须闭环（软）
        if gate == "gate" and data.get("which") == "event_page":
            closed = any(
                (dd.get("data") or {}).get("gate") == "event_page"
                and (dd.get("data") or {}).get("done") is True
                and 0 <= float(dd.get("rel") or 0.0) - rel <= WIN_EVENT_CLOSE
                for dd in decisions[i + 1:]
            )
            if not closed and not _stage_changed_between(events, rel, rel + WIN_EVENT_CLOSE):
                soft.append(f"[I5] t={rel:.1f}s 进入事件页，{WIN_EVENT_CLOSE:.0f}s 内没看到处理完成")

    return hard, soft


def gate_sequence(decisions: list[dict]) -> list[str]:
    return [str((d.get("data") or {}).get("gate")) for d in decisions]


def record_expectation(session: Path, decisions: list[dict]) -> Path:
    path = session / EXPECT_NAME
    payload = {
        "gates": gate_sequence(decisions),
        "count": len(decisions),
        "reviewed": False,
        "note": "reviewed=false：人工审核决策链正确后再改成 true，--check 才会把它当基线",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def check_expectation(session: Path, decisions: list[dict]) -> tuple[bool, str]:
    path = session / EXPECT_NAME
    if not path.is_file():
        return True, f"（无 {EXPECT_NAME}，跳过基线比对；用 --record 生成）"
    try:
        exp = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:                 # noqa: BLE001
        return False, f"期望文件读不了：{type(exc).__name__}: {exc}"
    if not exp.get("reviewed"):
        return True, "（基线 reviewed=false，只提示不判定）"
    got = gate_sequence(decisions)
    want = list(exp.get("gates") or [])
    if got == want:
        return True, f"决策序列与基线一致（{len(got)} 条）"
    n = min(len(got), len(want))
    for i in range(n):
        if got[i] != want[i]:
            return False, f"第 {i} 条决策分歧：当前 {got[i]!r} ≠ 基线 {want[i]!r}"
    return False, f"长度分歧：当前 {len(got)} 条 ≠ 基线 {len(want)} 条"


def run_one(session: Path, record: bool, check: bool, verbose: bool) -> int:
    events, decisions = load_decisions(session)
    print(f"\n=== {session.name} ===")
    if not events:
        print("  ✗ 没有 events.jsonl")
        return 1
    if not decisions:
        print(f"  该 session 没有决策事件（{len(events)} 条事件）"
              "—— 2026-11-26 21:5x 之前录的，只能做结构检查")
        return 0
    hard, soft = check_invariants(events, decisions)
    print(f"  决策 {len(decisions)} 条：{ {g: gate_sequence(decisions).count(g) for g in sorted(set(gate_sequence(decisions)))} }")
    if verbose:
        for d in decisions[:60]:
            data = d.get("data") or {}
            extra = {k: v for k, v in data.items() if k != "gate"}
            print(f"    t={float(d.get('rel') or 0):7.1f}s  {data.get('gate'):16s} {extra}")
    if record:
        print(f"  已写基线：{record_expectation(session, decisions)}")
    if check:
        ok, msg = check_expectation(session, decisions)
        print(f"  {'✓' if ok else '✗'} 基线比对：{msg}")
        if not ok:
            hard.append(f"[基线] {msg}")
    for h in hard:
        print(f"  ✗ {h}")
    for s in soft:
        print(f"  ⚠ {s}")
    print(f"  结果：{'FAIL' if hard else 'PASS'}（硬违规 {len(hard)}，软警告 {len(soft)}）")
    return 1 if hard else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="决策回放与不变量检查")
    ap.add_argument("--session", default="", help="session 目录")
    ap.add_argument("--all", action="store_true", help="扫全部 session（只看违规）")
    ap.add_argument("--record", action="store_true", help="把当前决策序列写成基线")
    ap.add_argument("--check", action="store_true", help="与基线比对")
    ap.add_argument("--verbose", "-v", action="store_true", help="打印决策时间线")
    args = ap.parse_args()

    if args.all:
        dirs = sorted([d for d in SESSIONS.glob("*") if d.is_dir()]) if SESSIONS.is_dir() else []
        if not dirs:
            print("  没有 session")
            return 0
        bad = 0
        with_dec = 0
        for d in dirs:
            events, decisions = load_decisions(d)
            if not decisions:
                continue
            with_dec += 1
            hard, soft = check_invariants(events, decisions)
            if hard or soft:
                print(f"\n=== {d.name}（决策 {len(decisions)}）===")
                for h in hard:
                    print(f"  ✗ {h}")
                for s in soft:
                    print(f"  ⚠ {s}")
            bad += 1 if hard else 0
        print(f"\n  有决策事件的 session：{with_dec}/{len(dirs)}   硬违规：{bad}")
        return 1 if bad else 0

    if not args.session:
        print("  需要 --session 或 --all")
        return 2
    sess = Path(args.session)
    if not sess.is_absolute():
        sess = PROJECT / sess
    if not sess.is_dir():
        print(f"  ✗ 目录不存在：{sess}")
        return 2
    return run_one(sess, args.record, args.check, args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
