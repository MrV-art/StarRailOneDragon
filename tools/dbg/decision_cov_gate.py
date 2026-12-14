# -*- coding: utf-8 -*-
"""闸门 ㉚：**决策函数的覆盖率下限**（作者 2026-12-13 要求）。

事故背景（同一天）：
    `_ENGAGE_TRIED_AREAS |= ...` 造成 UnboundLocalError，战斗分支整段被 except 吞掉，
    真机表现是「首领区不开怪、只会盲走」，而 **30 道闸全绿** —— 因为
    `_battle_step` 覆盖率只有 **1%**：之前的测试只做"源码结构断言"（检查某行代码在不在），
    从来没真正执行过这些决策函数。

本闸门的做法：
    1. 只跑 `tests/test_decision_smoke.py`（打桩冒烟，约 9 秒）—— 不拖慢 pre-commit；
    2. 用 coverage 统计**每个决策函数自己的行覆盖率**；
    3. 与基线 `tools/dev/decision_cov_baseline.json` 比较：**低于基线 ⇒ 红**。

棘轮语义（与 ㉖ 裸 OCR 闸门一致）：
    · 基线只许**调高**（`--update` 时取 max(现基线, 实测)）；
    · 补了测试就 `--update` 抬上去，之后谁删测试/改坏分支都会红。

用法：
    python tools/dbg/decision_cov_gate.py            # 检查
    python tools/dbg/decision_cov_gate.py --update   # 抬基线（只升不降）
    python tools/dbg/decision_cov_gate.py --selftest # 自测
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASELINE = os.path.join(REPO, "tools", "dev", "decision_cov_baseline.json")
SMOKE_TEST = os.path.join(REPO, "tests", "test_decision_smoke.py")
SMOKE_TESTS = (SMOKE_TEST, os.path.join(REPO, "tests", "test_station_select_smoke.py"))
RUNNER = os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "runner.py")

#: 受本闸门保护的决策函数（作者 2026-12-13 指定：这些函数出事最贵）
TARGETS = (
    "_battle_step",
    "_flow_step_once_raw",
    "_handle_event_ui",
    "_strafe_checked",
    "_prompt_label",
    # ★ 2026-12-14（FMEA M4）：站点卡选择加入覆盖率闸门名单。
    #   事故背景：它此前**不在名单** ⇒ 0% 覆盖也不报警，盲点选卡一直潜伏。
    "_handle_station_select",
)


def _py() -> str:
    """挑一个**装了 coverage** 的解释器。

    ★ 2026-12-13 实机踩到：pre-commit 的 entry 用的是 `S:/_PROGRAM_Python/python.exe`，
      而 `coverage/vulture/mypy` 是装进项目 `.venv` 的 ⇒ 闸门在钩子里报
      "coverage 数据缺失"，手工跑却正常（手工用的是 venv python）。
      这里优先用仓库自带的 venv，找不到才退回当前解释器。
    """
    venv_py = os.path.join(REPO, ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_py):
        return venv_py
    return sys.executable


def _measure() -> dict:
    """跑冒烟测试 + coverage，返回 {函数名: 覆盖率%}。"""
    for f in (".coverage", "cov_gate.json"):
        try:
            os.remove(os.path.join(REPO, f))
        except OSError:
            pass
    _exist = [p for p in SMOKE_TESTS if os.path.isfile(p)]
    subprocess.run([_py(), "-m", "coverage", "run",
                    "--source=src/sr_od/app/div_uni/m7a_port",
                    "-m", "pytest", *_exist, "-q", "--no-header"],
                   cwd=REPO, capture_output=True, text=True)
    subprocess.run([_py(), "-m", "coverage", "json", "-o", "cov_gate.json"],
                   cwd=REPO, capture_output=True, text=True)
    data_path = os.path.join(REPO, "cov_gate.json")
    if not os.path.isfile(data_path):
        return {}
    with open(data_path, encoding="utf-8") as fh:
        data = json.load(fh)
    runner = None
    for k, v in data.get("files", {}).items():
        if k.endswith("runner.py"):
            runner = v
    if runner is None:
        return {}
    executed = set(runner.get("executed_lines") or [])
    missing = set(runner.get("missing_lines") or [])
    with open(RUNNER, encoding="utf-8") as fh:
        src = fh.read().split("\n")
    defs = [(m.group(1), i) for i, ln in enumerate(src, 1)
            if (m := re.match(r"^def (\w+)", ln))]
    out: dict = {}
    for idx, (name, start) in enumerate(defs):
        if name not in TARGETS:
            continue
        end = defs[idx + 1][1] - 1 if idx + 1 < len(defs) else len(src)
        code = set(range(start, end + 1)) & (executed | missing)
        out[name] = round(100.0 * len(code & executed) / max(1, len(code)))
    return out


def _load_baseline() -> dict:
    try:
        with open(BASELINE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return {}


def _save_baseline(d: dict) -> None:
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="闸门 ㉚ 决策函数覆盖率下限")
    ap.add_argument("--update", action="store_true", help="抬基线（只升不降）")
    ap.add_argument("--selftest", action="store_true", help="自测：伪造一次下跌必须被抓")
    args = ap.parse_args()

    if args.selftest:
        fake_base = {"_battle_step": 71, "_flow_step_once_raw": 23}
        measured = {"_battle_step": 10, "_flow_step_once_raw": 23}
        bad = [k for k, v in measured.items() if v < fake_base[k] - 2]
        print("自测：伪造下跌被识别 =", bad)
        return 0 if bad == ["_battle_step"] else 1

    if not os.path.isfile(SMOKE_TEST):
        print("❌ 闸门 ㉚：缺 %s（决策函数必须有冒烟测试）" % SMOKE_TEST)
        return 1
    measured = _measure()
    if not measured:
        print("❌ 闸门 ㉚：coverage 数据缺失或 runner.py 未解析到（检查 coverage 是否可用）")
        return 1

    base = _load_baseline()
    if args.update:
        merged = dict(base)
        for k, v in measured.items():
            merged[k] = max(int(merged.get(k, 0)), int(v))
        _save_baseline(merged)
        print("✅ 基线已更新（只升不降）：")
        for k in sorted(merged):
            flag = "↑" if int(measured.get(k, 0)) > int(base.get(k, 0)) else "="
            print("   %-24s %3d%% %s" % (k, merged[k], flag))
        return 0

    bad = []
    for name, cur in sorted(measured.items()):
        floor = int(base.get(name, 0))
        if cur < floor - 2:      # 留 2% 抖动余量
            bad.append((name, floor, cur))
    if bad:
        print("❌ 闸门 ㉚：决策函数覆盖率**低于基线**：")
        for name, floor, cur in bad:
            print("   %-24s 基线 %d%% → 现在 %d%%" % (name, floor, cur))
        print("   修法：补/修 tests/test_decision_smoke.py；确属重构导致行数变化可用 --update。")
        return 1

    print("✅ 决策函数覆盖率（闸门 ㉚）：")
    for name, cur in sorted(measured.items()):
        print("   %-24s %3d%%（基线 %3d%%）" % (name, cur, int(base.get(name, 0))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
