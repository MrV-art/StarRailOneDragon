# -*- coding: utf-8 -*-
"""**状态机完备性检查**（L11）—— 每个状态都必须有明确的出边，unknown 不许动。

由来（作者 2026-11-30）：「把状态机做好，确保每个状态都能转换」。
今天踩过的坑全都属于"某个状态没有出边 / 出边乱按"：

  · `unknown` 下按 ESC ⇒ 在世界里就是开/关手机菜单 ⇒ 疯狂 ESC
  · 入口链停在 `du_confirm` 却没人处理 ⇒ 判入口失败
  · `reward_panel` 被判成 `world_entrance` ⇒ 卡在上面
  · **两个 m2_live 实例同时在跑** ⇒ 一个按 ESC 另一个也在按 = "疯狂按 ESC"

本闸门做三件事（全静态，秒级）：
  R1  `_screen_kind()` 里 return 的状态集合 必须与 `docs/状态机.md` 状态表完全一致
      （多一个没登记的 ⇒ FAIL；登记了但代码不返回 ⇒ FAIL）
  R2  状态表里除 `unknown` 外，每行都必须写明"动作"与"期望去向"
  R3  `m2_live.py` 必须有单实例锁（多人同时跑是最常见的"疯狂按键"来源）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
DOC = ROOT / "docs" / "状态机.md"
M2LIVE = ROOT / "tools" / "dbg" / "m2_live.py"


def code_states() -> set[str]:
    """从 `_screen_kind()` 里抓所有 `return \"xxx\"`。"""
    src = RUNNER.read_text(encoding="utf-8")
    m = re.search(r"(?ms)\ndef _screen_kind\(.*?(?=\ndef )", src)
    if not m:
        return set()
    return set(re.findall(r'return\s+"([a-z_]+)"', m.group(0)))


def doc_states() -> list[tuple[str, list[str]]]:
    """解析状态表：| `state` | 判据 | 动作 | 去向 | ..."""
    if not DOC.is_file():
        return []
    rows = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        name = cells[0].strip("`").strip()
        if not re.fullmatch(r"[a-z_]+", name):
            continue
        rows.append((name, cells))
    return rows


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    bad: list[str] = []
    cs = code_states()
    rows = doc_states()
    ds = {r[0] for r in rows}

    if not cs:
        bad.append("抓不到 _screen_kind() 里的 return 状态")
    for s in sorted(cs - ds):
        bad.append(f"代码会返回 `{s}`，但 docs/状态机.md 没登记（缺出边定义）")
    for s in sorted(ds - cs):
        bad.append(f"docs/状态机.md 登记了 `{s}`，但 _screen_kind() 不返回它（死条目）")

    for name, cells in rows:
        if name == "unknown":
            continue
        act, dst = cells[2], cells[3]
        if not act or act in ("-", "—"):
            bad.append(f"`{name}` 没写动作（状态机必须有出边）")
        if not dst or dst in ("-", "—"):
            bad.append(f"`{name}` 没写期望去向")

    src2 = M2LIVE.read_text(encoding="utf-8") if M2LIVE.is_file() else ""
    if "single_instance" not in src2 and "实例已在运行" not in src2:
        bad.append("tools/dbg/m2_live.py 缺少**单实例锁**（两个实例同时跑 = 疯狂按键）")

    if bad:
        for b in bad:
            print(f"  X {b}")
        print("  结果：FAIL")
        return 1
    print(f"  OK {len(cs)} 个状态：代码与文档一致，且每行都有动作+去向；m2_live 有单实例锁")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
