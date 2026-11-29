# -*- coding: utf-8 -*-
"""L6：**设计意图保护检查** —— 意图必须指到真实存在的闸门。

由来（2026-11-29，作者指出沟通问题）：
  作者的设计是「找门分两级：fine 微调 / search 转一圈；一圈没有 ⇒ **立刻重置**，
  不要卡在那里等半天」。我实现成了「一圈没有 ⇒ 逐扇排除 → 盲走 → 扫场 → 最后才重置」，
  r99 因此空转 150 秒。根因**不是编码**，而是"设计意图只存在于对话/注释里，没有结构约束"，
  于是每次"加个兜底更稳"的冲动都会把意图冲淡一点。

本闸门把意图变成机械检查：
  R1  `docs/设计意图.md` 里状态为 ✅ 的行，其「闸门」列必须是 pre-commit 里真实存在的 hook id
      （或 `tools/dbg/<name>_test.py` / `tests/test_<name>.py` 文件），否则 FAIL；
  R2  ❌（未保护）行数不得超过 `docs/设计意图-未保护上限.txt` 里的额度 ⇒ 只许降不许升；
  R3  表里每行必须有 ID 与状态，格式坏掉即 FAIL（防止有人把表改烂让检查空转）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "设计意图.md"
BUDGET = ROOT / "docs" / "设计意图-未保护上限.txt"
PRECOMMIT = ROOT / ".pre-commit-config.yaml"


def _hook_ids() -> set[str]:
    txt = PRECOMMIT.read_text(encoding="utf-8")
    return set(re.findall(r"(?m)^\s*-?\s*id:\s*([A-Za-z0-9_\-]+)\s*$", txt))


def _gate_exists(name: str, hooks: set[str]) -> bool:
    name = name.strip().strip("`")
    if not name:
        return False
    if name in hooks:
        return True
    slug = name.replace("-", "_")
    return (ROOT / "tools" / "dbg" / f"{slug}_test.py").is_file() \
        or (ROOT / "tests" / f"test_{slug}.py").is_file()


def main() -> int:
    if not DOC.is_file():
        print(f"  X 缺少设计意图登记表：{DOC}")
        return 1
    hooks = _hook_ids()
    rows = re.findall(r"(?m)^\|\s*(I\d+)\s*\|(.+?)\|(.+?)\|(.+?)\|(.+?)\|\s*$",
                      DOC.read_text(encoding="utf-8"))
    if len(rows) < 5:
        print(f"  X 意图表解析到 {len(rows)} 行（<5），可能格式被改坏")
        return 1
    bad: list[str] = []
    unprotected: list[str] = []
    for rid, _intent, _loc, gate, status in rows:
        status = status.strip()
        if status not in ("✅", "❌"):
            bad.append(f"{rid} 状态列是 {status!r}（只允许 ✅ / ❌）")
            continue
        if status == "✅":
            if not _gate_exists(gate, hooks):
                bad.append(f"{rid} 标了 ✅ 但闸门不存在：{gate.strip()}")
        else:
            unprotected.append(rid)
    limit = 999
    if BUDGET.is_file():
        m = re.search(r"(?m)^\s*(\d+)\s*$", BUDGET.read_text(encoding="utf-8"))
        if m:
            limit = int(m.group(1))
    print(f"  意图 {len(rows)} 条：受保护 {len(rows)-len(unprotected)}，未保护 {len(unprotected)}"
          f"（额度 {limit}）")
    if unprotected:
        print("  ! 未保护的意图：" + ", ".join(unprotected))
    if len(unprotected) > limit:
        bad.append(f"未保护意图 {len(unprotected)} 条 > 额度 {limit}（额度只许降，不许升）")
    if bad:
        for b in bad:
            print(f"  X {b}")
        print("  结果：FAIL")
        return 1
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
