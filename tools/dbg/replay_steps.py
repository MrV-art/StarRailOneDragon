# -*- coding: utf-8 -*-
"""**离线回放**：把实机录下来的每一帧重新喂给当前代码，检查判据有没有退化。

配套 `m7a_port/recorder.py`（实机 `SR_OD_RECORD=1` 时逐步录制）。

用法：
    python tools/dbg/replay_steps.py                 # 用 debug/steps 里最新的 session
    python tools/dbg/replay_steps.py <session目录>

每帧重算：`_screen_kind()` / 事件标题牌数量 / 门（fast 模式），
并与录制时写的元数据对比 —— 不一致就打印，用来定位"改坏了哪一步"。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STEPS = ROOT / "debug" / "steps"
sys.path.insert(0, str(ROOT / "src"))


def load_index(session: Path) -> list[dict]:
    idx = session / "index.jsonl"
    if not idx.is_file():
        return []
    return [json.loads(l) for l in idx.read_text(encoding="utf-8").splitlines() if l.strip()]


def read_frame(path: Path):
    import cv2
    import numpy as np

    try:
        return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from sr_od.app.div_uni.m7a_port import runner as R

    session = Path(argv[1]) if len(argv) > 1 else None
    if session is None:
        if not STEPS.is_dir():
            print(f"  ! 没有录制目录 {STEPS}")
            return 1
        dirs = sorted([p for p in STEPS.iterdir() if p.is_dir()],
                      key=lambda p: p.stat().st_mtime, reverse=True)
        if not dirs:
            print("  ! debug/steps 里没有 session")
            return 1
        session = dirs[0]
    rows = load_index(session)
    print(f"  回放 {session.name}：索引 {len(rows)} 条")
    changed = 0
    for row in rows:
        fname = row.get("file")
        tag = row.get("tag", "")
        _meta = row.get("meta") or {}
        if not fname:
            continue
        frame = read_frame(session / fname)
        if frame is None:
            print(f"  ! 读不了 {fname}")
            continue
        kind = R._screen_kind(frame)
        titles = R._find_event_titles(bgr=frame)
        door = R._frame_door_box(fast=True)
        rec_kind = tag[5:] if tag.startswith("kind_") else ""
        flag = ""
        if rec_kind and rec_kind != kind:
            flag = f"  ← 录制时={rec_kind}"
            changed += 1
        print(f"  {fname:34} tag={tag:14} 现判={kind:14} 标题牌={len(titles)} "
              f"门={'有' if door else '无'}{flag}")
    print(f"  共 {len(rows)} 条，判定与录制不一致 {changed} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
