# -*- coding: utf-8 -*-
"""闸门 case-corpus：新出现的手动录制会话，必须在语料库/断言里被消费。

规约见 `docs/识别素材规约.md`。两种消费方式都认：
  ① 语料库条目（tests/data/cases/*.jsonl）的 `source` 里出现会话名；
  ② 旧做法：帧复制进 tests/data 且文件名出现在 tests/*.py 里。

跳过条件：SKIP_CASE_GATE=1（输出会要求写清为什么这批素材无效）。
"""
from __future__ import annotations

import glob
import io
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
SHOTS = r"D:\_GAME_miHoYoAutomation\debug_shots"
CASES = os.path.join(REPO, "tests", "data", "cases")
DATA = os.path.join(REPO, "tests", "data")


def _case_sources() -> str:
    blob = []
    for p in glob.glob(os.path.join(CASES, "*.jsonl")):
        blob.append(io.open(p, encoding="utf-8").read())
    return "\n".join(blob)


def _test_blob() -> str:
    blob = []
    for p in glob.glob(os.path.join(REPO, "tests", "*.py")):
        blob.append(io.open(p, encoding="utf-8", errors="replace").read())
    return "\n".join(blob)


def main() -> int:
    if os.environ.get("SKIP_CASE_GATE") == "1":
        print("[case-corpus] SKIP_CASE_GATE=1 ⇒ 跳过（请在提交说明里写清素材为什么无效）")
        return 0

    sessions = sorted(
        os.path.basename(d) for d in glob.glob(os.path.join(SHOTS, "path_record", "*")) if os.path.isdir(d)
    )
    if not sessions:
        print("[case-corpus] 没有手动录制会话，跳过")
        return 0

    cases = _case_sources()
    tests = _test_blob()
    images = [os.path.basename(p) for p in glob.glob(os.path.join(DATA, "*.jpg"))
              + glob.glob(os.path.join(DATA, "*.png"))]

    missing = []
    for sess in sessions:
        consumed = sess in cases
        if not consumed:
            # 旧做法：该会话的帧被复制进 tests/data 且在测试里被引用
            consumed = any(n.startswith(sess) and n in tests for n in images)
        if not consumed:
            missing.append(sess)

    if missing:
        print("[case-corpus] ❌ 这些手动录制会话还没进语料库：")
        for s in missing[:12]:
            print(f"  - {s}")
        print("\n两种登记方式（见 docs/识别素材规约.md）：")
        print("  ① python tools\\dbg\\cases.py add --domain ocr ... --source 'path_record/<会话> ...'")
        print("  ② 把关键帧复制成 tests/data/<会话>_*.jpg 并在 tests/*.py 里断言")
        return 1

    print(f"[case-corpus] ✅ {len(sessions)} 个会话都已入库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
