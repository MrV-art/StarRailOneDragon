# -*- coding: utf-8 -*-
"""**步骤录制器**：实机每走一步就存一帧 + 一条元数据，之后离线回放。

作者 2026-11-30：「每做一步就截一张图…后面我们就可以使用这些截图来仿真测试」

用法（默认关闭，避免平时跑一局就把磁盘塞满）：

    $env:SR_OD_RECORD = "1"        # 打开
    python tools/dbg/m2_live.py ...   # 正常跑，会写 debug/steps/<session>/
    python tools/dbg/replay_steps.py debug/steps/<session>   # 离线回放校验

产物：
    debug/steps/<session>/0001_turn_9.0deg.jpg
    debug/steps/<session>/0002_kind_pause.jpg
    debug/steps/<session>/index.jsonl        # 每行一条 {seq, ts, tag, meta, file}

回放的价值：同一个界面以后改判据/改流程，**不用再开游戏**就能验证有没有退化
（`tests/test_step_replay.py` 会用最新的一个 session 做回归）。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
STEPS_ROOT = ROOT / "debug" / "steps"
MAX_FRAMES = int(os.getenv("SR_OD_RECORD_MAX", "1500"))


class StepRecorder:
    def __init__(self, enabled: bool | None = None, tag: str | None = None):
        self.enabled = (os.getenv("SR_OD_RECORD", "0") == "1") if enabled is None else enabled
        self.seq = 0
        self.saved = 0
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.dir = STEPS_ROOT / (tag or stamp)
        self._index = None
        if self.enabled:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._index = (self.dir / "index.jsonl").open("a", encoding="utf-8")

    def record(self, tag: str, frame=None, **meta) -> None:
        """记一步。给 frame 就存图（受 MAX_FRAMES 限制），否则只记元数据。"""
        if not self.enabled:
            return
        self.seq += 1
        path = None
        if frame is not None and self.saved < MAX_FRAMES:
            try:
                import cv2

                safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in tag)[:40]
                path = self.dir / f"{self.seq:04d}_{safe}.jpg"
                ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    buf.tofile(str(path))          # 中文路径安全
                    self.saved += 1
                else:
                    path = None
            except Exception:                      # noqa: BLE001
                path = None
        row = {"seq": self.seq, "ts": round(time.time(), 3), "tag": tag,
               "meta": meta, "file": path.name if path else None}
        try:
            if self._index is not None:
                self._index.write(json.dumps(row, ensure_ascii=False) + "\n")
                self._index.flush()
        except Exception:                          # noqa: BLE001
            pass

    def close(self) -> None:
        try:
            if self._index is not None:
                self._index.close()
        except Exception:                          # noqa: BLE001
            pass


_REC: StepRecorder | None = None


def get() -> StepRecorder:
    global _REC
    if _REC is None:
        try:
            from sr_od.app.div_uni.m7a_port import runner as _R

            tag = getattr(_R, "_RECORD_TAG", None)
        except Exception:                          # noqa: BLE001
            tag = None
        _REC = StepRecorder(tag=tag)
    return _REC


def record(tag: str, frame=None, **meta) -> None:
    """便捷入口：录制关闭时是**零成本**（一个属性判断）。"""
    rec = get()
    if not rec.enabled:
        return
    rec.record(tag, frame, **meta)
    if rec.seq % 200 == 0:
        print(f"  [录制] 已记录 {rec.seq} 步 / {rec.saved} 帧 → {rec.dir}", file=sys.stderr)
