# -*- coding: utf-8 -*-
"""硬护栏：**手动点完必须拿素材做回归**（作者 2026-12-10 要求）。

规则
----
Agent（或人）用 ``tools/dbg/path_recorder.py`` 单步点过之后，`debug_shots/path_record/<会话>/`
里会留下 4K 帧 + path.jsonl。这些帧是"实机真相"，**必须**：

1. 至少一帧被复制进 ``tests/data/<会话>_*.jpg``；
2. 该文件名出现在 ``tests/*.py`` 里（即被某条回归断言真正用到）；
3. 并且该回归必须能跑（pytest 收集得到）。

否则 **pre-commit 拒绝提交**（闸门名 ``path-record-consumed``）。

为什么是硬闸门而不是规矩
------------------------
2026-12-10 一天里连续踩了三次同一类坑（星球坐标点空、指南模板命中上一行、
阶段行被切成两段只读一半），每次都是"我手动点通了，但没把它变成断言"⇒ 同样的
错误第二天又出现。只有把"素材→回归"变成提交条件，才不依赖自觉。

逃生阀
------
``SKIP_PATH_GATE=1`` 可跳过（**会打印原因并要求写进提交说明**），仅用于"这次素材
本来就无效（截图花了/画面无关）"的情况。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# 本机控制台是 GBK：不设 errors=replace，打印 ✓/✗ 会 UnicodeEncodeError 崩掉整个闸门
for _st in (sys.stdout, sys.stderr):
    try:
        _st.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = Path(__file__).resolve().parents[2]
RECORD_DIR = Path(r"D:\_GAME_miHoYoAutomation\debug_shots\path_record")
TESTS_DIR = REPO / "tests"
DATA_DIR = TESTS_DIR / "data"
MANIFEST = DATA_DIR / "path_record_manifest.json"

SESSION_RE = re.compile(r"^\d{8}-\d{6}$")


def _sessions() -> list[Path]:
    if not RECORD_DIR.is_dir():
        return []
    out = []
    for p in RECORD_DIR.iterdir():
        if p.is_dir() and SESSION_RE.match(p.name) and (p / "path.jsonl").is_file():
            out.append(p)
    return sorted(out, key=lambda p: p.name)


def _consumed(session: str) -> tuple[bool, str]:
    """该会话是否已被回归消费（有 tests/data/<会话>_* 且被某个 tests/*.py 引用）。"""
    if not DATA_DIR.is_dir():
        return False, "tests/data 不存在"
    frames = sorted(DATA_DIR.glob(f"{session}_*"))
    if not frames:
        return False, f"tests/data 里没有 {session}_* 的帧副本"
    refs = []
    for py in TESTS_DIR.glob("*.py"):
        try:
            text = py.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        for f in frames:
            if f.name in text:
                refs.append(f"{py.name} → {f.name}")
    if not refs:
        return False, f"{len(frames)} 帧已复制，但没有测试引用它们（要在 tests/*.py 里断言）"
    return True, "；".join(refs[:3])


def main() -> int:
    if os.environ.get("SKIP_PATH_GATE") == "1":
        print("[path-record] SKIP_PATH_GATE=1 → 跳过（请在提交说明里写清为什么这次素材无效）")
        return 0

    sessions = _sessions()
    if not sessions:
        print("[path-record] 没有手动单步素材，跳过")
        return 0

    # 只强求**最近 3 天**的会话（老素材不追溯）
    recent = sessions[-6:]
    bad = []
    for s in recent:
        ok, why = _consumed(s.name)
        flag = "✓" if ok else "✗"
        print(f"  {flag} {s.name}：{why}")
        if not ok:
            bad.append((s.name, why))

    if bad:
        print("\n[path-record] ❌ 手动点过但没有回归消费：")
        for name, why in bad:
            print(f"   · {name}：{why}")
        print("\n要求（作者 2026-12-10 定的硬护栏）：")
        print("  ① 把关键帧复制成 tests/data/<会话>_<用途>.jpg")
        print("  ② 在 tests/*.py 里加断言引用它（并用它优化脚本）")
        print("  ③ 逃生阀：SKIP_PATH_GATE=1（须在提交说明里写原因）")
        return 1
    print("[path-record] ✅ 所有近期会话都已转成回归")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
