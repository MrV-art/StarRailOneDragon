"""巡逻 / 扫场**覆盖率报表**：把"N 次实机都在瞎转"变成可量化的数字。

为什么要它（2026-11-27 00:5x）
------------------------------
之前复盘只会说"巡逻 11 段 + 扫场 4×25 秒都没找到门"，但没有数字说明
**这些时间里到底有多少是真在走、多少是被墙挡住原地转**。
现在巡逻每段都用画面签名比较，记 ``moved_legs`` / ``blocked_legs``，
扫场记 ``hit``，于是可以算出"有效率"。

用法::

    python tools\\dbg\\patrol_report.py                 # 汇总全部 session
    python tools\\dbg\\patrol_report.py --session <dir>  # 单个 session
    python tools\\dbg\\patrol_report.py --tail 10       # 只看最近 10 个有数据的

指标
----
* **段有效率** = 移动过的段 / 总段数（低 ⇒ 一直在撞墙/被卡）
* **盲转时长** = 巡逻秒数 + 扫场秒数（这段时间没找到门）
* **出门成功率** = 有 ``station_pick`` 的 session / 有找门行为的 session
* **候选拒绝率** = ``door_candidate(rejected)`` / 全部候选尝试

> 数据来源：``events.jsonl`` 里的 ``decision`` 事件（gate=patrol / sweep / find_door /
> door_candidate / station_pick）。2026-11-26 22:0x 之前的 session 没有这些事件。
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


def _decisions(session: Path) -> list[dict]:
    ev = session / "events.jsonl"
    if not ev.is_file():
        return []
    out = []
    for line in ev.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except Exception:                    # noqa: BLE001
            continue
        if e.get("kind") == "decision":
            d = dict(e.get("data") or {})
            d["rel"] = e.get("rel")
            out.append(d)
    return out


def summarize(session: Path) -> dict | None:
    ds = _decisions(session)
    if not ds:
        return None
    m = {
        "session": session.name,
        "patrol_calls": 0, "patrol_seconds": 0.0,
        "legs": 0, "moved_legs": 0, "blocked_legs": 0,
        "sweeps": 0, "sweep_seconds": 0.0, "sweep_hits": 0,
        "find_door_ok": 0, "find_door_fail": 0,
        "cand_approach": 0, "cand_rejected": 0, "cand_stage": 0,
        "station_picks": 0,
    }
    for d in ds:
        g = d.get("gate")
        phase = d.get("phase")
        if g == "patrol":
            if phase == "start":
                m["patrol_calls"] += 1
            elif phase == "end":
                m["patrol_seconds"] += float(d.get("seconds") or 0.0)
                m["legs"] += int(d.get("legs") or 0)
                m["moved_legs"] += int(d.get("moved_legs") or 0)
                m["blocked_legs"] += int(d.get("blocked_legs") or 0)
        elif g == "sweep":
            if phase == "start":
                m["sweeps"] += 1
                m["sweep_seconds"] += float(d.get("max_seconds") or 0.0)
            elif phase == "end" and d.get("hit"):
                m["sweep_hits"] += 1
        elif g == "find_door":
            m["find_door_ok" if d.get("ok") else "find_door_fail"] += 1
        elif g == "door_candidate":
            r = d.get("result")
            if r == "approach":
                m["cand_approach"] += 1
            elif r == "rejected":
                m["cand_rejected"] += 1
            elif r == "stage_changed":
                m["cand_stage"] += 1
        elif g == "station_pick":
            m["station_picks"] += 1
    m["move_rate"] = (m["moved_legs"] / m["legs"]) if m["legs"] else None
    m["blind_seconds"] = m["patrol_seconds"] + m["sweep_seconds"]
    m["did_door_search"] = bool(m["find_door_ok"] or m["find_door_fail"] or m["cand_approach"])
    return m


def _fmt(m: dict) -> str:
    mr = "  -  " if m["move_rate"] is None else f"{m['move_rate'] * 100:4.0f}%"
    return (f"  {m['session']:<34} 巡逻 {m['patrol_calls']:2d} 次/{m['patrol_seconds']:5.0f}s"
            f"  段 {m['legs']:2d}（移动 {m['moved_legs']:2d}/受阻 {m['blocked_legs']:2d}，{mr}）"
            f"  扫场 {m['sweeps']} 次/{m['sweep_seconds']:4.0f}s"
            f"  找门 {m['find_door_ok']}✓/{m['find_door_fail']}✗"
            f"  候选 {m['cand_approach']}试/{m['cand_rejected']}拒"
            f"  选址 {m['station_picks']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="巡逻/扫场覆盖率报表")
    ap.add_argument("--session", default="", help="只看某个 session")
    ap.add_argument("--tail", type=int, default=0, help="只看最近 N 个")
    args = ap.parse_args()

    if args.session:
        p = Path(args.session)
        if not p.is_absolute():
            p = PROJECT / p
        m = summarize(p)
        if m is None:
            print(f"  {p.name} 没有 decision 事件")
            return 0
        print(_fmt(m))
        return 0

    dirs = sorted([d for d in SESSIONS.glob("*") if d.is_dir()]) if SESSIONS.is_dir() else []
    rows = [m for m in (summarize(d) for d in dirs) if m]
    if args.tail:
        rows = rows[-args.tail:]
    if not rows:
        print("  没有可统计的 session（decision 事件从 2026-11-26 22:0x 开始有）")
        return 0

    print(f"  有决策数据的 session：{len(rows)}/{len(dirs)}")
    for m in rows:
        print(_fmt(m))

    def tot(k: str) -> float:
        return sum(float(m.get(k) or 0) for m in rows)

    legs = tot("legs")
    print("\n  ---- 合计 ----")
    print(f"  巡逻 {int(tot('patrol_calls'))} 次 / {tot('patrol_seconds'):.0f}s；"
          f"段 {int(legs)}（移动 {int(tot('moved_legs'))} / 受阻 {int(tot('blocked_legs'))}，"
          f"段有效率 {(tot('moved_legs') / legs * 100) if legs else 0:.0f}%）")
    print(f"  扫场 {int(tot('sweeps'))} 次 / {tot('sweep_seconds'):.0f}s（命中 {int(tot('sweep_hits'))}）")
    print(f"  **盲转时长** = {tot('blind_seconds'):.0f}s"
          f"（平均每个 session {tot('blind_seconds') / len(rows):.0f}s）")
    searched = [m for m in rows if m["did_door_search"]]
    ok = [m for m in searched if m["station_picks"]]
    print(f"  出门成功率：{len(ok)}/{len(searched)}"
          f"（{len(ok) / len(searched) * 100 if searched else 0:.0f}% 的找门尝试最终选到了站点）")
    ca = tot("cand_approach")
    cr = tot("cand_rejected")
    if ca:
        print(f"  门候选拒绝率：{cr:.0f}/{ca:.0f} = {cr / ca * 100:.0f}%（越高说明 YOLO 候选越不可靠）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
