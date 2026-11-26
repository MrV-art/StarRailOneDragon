"""`decision_replay.py` 的自测：用**伪造 session** 检查每条不变量都能抓到违规。

伪造的 session 只需要 ``events.jsonl``（决策是结构化事件，不需要帧、不需要游戏）。
覆盖：

* 正常链路 ⇒ PASS；
* I1 未确认标签就选站点卡 ⇒ 硬违规；
* I2 在「造物调试台」前按 F ⇒ 硬违规（作者明令不许）；
* I3 按了 F 但没有结果事件 ⇒ 硬违规；
* I4 环视没找到门却没有任何跟进 ⇒ 软警告；
* I5 进入事件页却从不处理完 ⇒ 软警告；
* ``--record`` 生成基线 → ``reviewed=true`` → ``--check`` 一致；改一条后 ⇒ 分歧。
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
TOOL = HERE / "decision_replay.py"

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def make_session(root: Path, name: str, events: list[dict]) -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    with (d / "events.jsonl").open("w", encoding="utf-8") as fp:
        for e in events:
            fp.write(json.dumps(e, ensure_ascii=False) + "\n")
    return d


def run(session: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(TOOL), "--session", str(session), *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def d(rel: float, **data) -> dict:
    return {"rel": rel, "kind": "decision", "data": data}


GOOD = [
    {"rel": 1.0, "kind": "state", "data": {"name": "IN_RUN/FIGHTING"}},
    d(30.0, gate="find_door", ok=True, path="visual"),
    d(32.0, gate="approach_door", result="label_ok", label="随意门"),
    d(33.0, gate="press_f", phase="press", label="随意门"),
    d(35.0, gate="press_f", phase="result", outcome="stage_changed"),
    d(80.0, gate="gate", which="station_select"),
    d(90.0, gate="station_pick", card="战斗"),
    d(120.0, gate="gate", which="other"),
    d(150.0, gate="event_page", clicks=8, done=True),
]


def main() -> int:
    print("=" * 66)
    print("decision_replay 自测（伪造 session 覆盖每条不变量）")
    print("=" * 66)
    root = Path(tempfile.mkdtemp(prefix="drt-"))

    # ---- 1) 正常链路 ----
    print("\n[1] 正常链路")
    s = make_session(root, "good", GOOD)
    rc, out = run(s)
    check(rc == 0, f"正常链路 ⇒ 退出码 0（实得 {rc}）")
    check("结果：PASS" in out, "正常链路 ⇒ 打印 PASS")

    # ---- 2) I1 未确认标签就选站点卡 ----
    print("\n[2] I1 未确认标签就选站点卡")
    s = make_session(root, "i1", [d(10.0, gate="station_pick", card="战斗")])
    rc, out = run(s)
    check(rc == 1, f"⇒ 退出码 1（实得 {rc}）")
    check("[I1]" in out, "⇒ 报出 I1")

    # ---- 3) I2 台座前按 F ----
    print("\n[3] I2 台座前按 F")
    s = make_session(root, "i2", [
        d(10.0, gate="press_f", phase="press", label="造物调试台"),
        d(12.0, gate="press_f", phase="result", outcome="panel"),
    ])
    rc, out = run(s)
    check(rc == 1, f"⇒ 退出码 1（实得 {rc}）")
    check("[I2]" in out, "⇒ 报出 I2")

    # ---- 4) I3 按 F 没有结果 ----
    print("\n[4] I3 按 F 没有结果事件")
    s = make_session(root, "i3", [d(10.0, gate="press_f", phase="press", label="事件")])
    rc, out = run(s)
    check(rc == 1, f"⇒ 退出码 1（实得 {rc}）")
    check("[I3]" in out, "⇒ 报出 I3")

    # ---- 5) I4 找门失败无跟进（软）----
    print("\n[5] I4 找门失败无跟进（软警告）")
    s = make_session(root, "i4", [d(10.0, gate="find_door", ok=False, turns=8)])
    rc, out = run(s)
    check(rc == 0, f"软警告不失败 ⇒ 退出码 0（实得 {rc}）")
    check("[I4]" in out, "⇒ 报出 I4")

    # ---- 6) I5 事件页不闭环（软）----
    print("\n[6] I5 事件页不闭环（软警告）")
    s = make_session(root, "i5", [d(10.0, gate="gate", which="event_page")])
    rc, out = run(s)
    check("[I5]" in out, "⇒ 报出 I5")

    # ---- 7) record → check ----
    print("\n[7] 基线：record → reviewed → check")
    s = make_session(root, "base", GOOD)
    rc, out = run(s, "--record")
    exp_path = s / "expect_decisions.json"
    check(exp_path.is_file(), "⇒ 生成 expect_decisions.json")
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    check(exp.get("reviewed") is False, "⇒ 默认 reviewed=false")
    rc, out = run(s, "--check")
    check(rc == 0 and "reviewed=false" in out, f"未审核时只提示（rc={rc}）")
    exp["reviewed"] = True
    exp_path.write_text(json.dumps(exp, ensure_ascii=False), encoding="utf-8")
    rc, out = run(s, "--check")
    check(rc == 0 and "一致" in out, f"审核后一致 ⇒ rc=0（实得 {rc}）")
    # 改坏一条 → 分歧
    bad = list(GOOD)
    bad[1] = d(30.0, gate="door_candidate", round=1, result="approach")
    s2 = make_session(root, "base2", bad)
    (s2 / "expect_decisions.json").write_text(json.dumps(exp, ensure_ascii=False), encoding="utf-8")
    rc, out = run(s2, "--check")
    check(rc == 1 and "分歧" in out, f"改坏一条 ⇒ rc=1 且报分歧（实得 {rc}）")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（I1~I5 + 基线比对 全部符合预期）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
