"""SessionRecorder —— 一次运行 = 一个 session 目录（帧库 + events.jsonl + meta.json）。

目录结构::

    debug/sessions/<YYYYmmdd-HHMMSS>/
        meta.json        # 开始时间、fps、帧数、游戏真实分辨率、git commit、备注、统计
        events.jsonl     # 每行一个事件（时间/类型/关联帧/数据）
        frames/000000.jpg ...   # 1920x1080 归一化帧（q85，约 150~250KB/帧）

要点
----
* **基线低帧率**（默认 1 fps）：够复盘流程，不爆盘；
* **滚动帧环**（默认 20 帧，存 JPEG 字节）：``snapshot(reason)`` 时把"事故前 20 帧"
  连同之后发生的几帧一起落盘 —— 这是复刻 ClashGO ``see`` 的做法，
  专治"门闪一下就丢"这类瞬时事故；
* 事件与帧互相引用：事件里有 ``frame``（最近一帧序号），回放页才能点到点上。
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Deque, Optional, Tuple

import cv2
import numpy as np


def _to_bgr(frame):
    """把控制器取到的帧转成 cv2 期望的 **BGR** 再编码。

    ★ 2026-11-26 01:5x 作者发现"截图颜色怪、像负片"：实测
      ``ctl.get_screenshot()`` 返回的是 **RGB**，而 ``cv2.imencode/imwrite`` 按 BGR 解释
      ⇒ 直接存会 **红蓝互换**（与真实画面平均差 27.1；换回 R/B 后只差 3.0）。
      检测管线不受影响（线上模板匹配一直走同一条 RGB 路径），但**录像与取证图颜色是错的**。
    """
    import numpy as np

    try:
        arr = np.asarray(frame)
    except Exception:                    # noqa: BLE001
        return frame
    if arr.ndim == 3 and arr.shape[2] >= 3:
        return arr[:, :, 2::-1] if arr.shape[2] == 3 else arr[:, :, [2, 1, 0]]
    return arr



def _jpeg(frame: np.ndarray, quality: int = 85) -> Optional[bytes]:
    ok, buf = cv2.imencode(".jpg", _to_bgr(frame), [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        return None
    return buf.tobytes()


class SessionRecorder:
    """帧库 + 事件日志。线程安全。"""

    def __init__(
        self,
        root: Path | str,
        name: str = "",
        fps: float = 1.0,
        max_frames: int = 1200,
        ring_size: int = 20,
        quality: int = 85,
        extra_meta: Optional[dict] = None,
    ):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        suffix = f"-{name}" if name else ""
        self.dir = Path(root) / f"{stamp}{suffix}"
        self.frames_dir = self.dir / "frames"
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self._events_path = self.dir / "events.jsonl"
        self._fp = open(self._events_path, "a", encoding="utf-8")
        self._lock = threading.RLock()
        self.fps = max(0.1, float(fps))
        self.max_frames = int(max_frames)
        self.quality = int(quality)
        self.ring: Deque[Tuple[float, bytes, dict]] = deque(maxlen=max(1, int(ring_size)))
        self.frames: list[dict] = []
        self.events: list[dict] = []
        self.started = time.time()
        self._t0 = time.monotonic()
        self._last_idx: Optional[int] = None
        self._stop = threading.Event()
        self._sampler: Optional[threading.Thread] = None
        self._pending_snapshots: list[dict] = []
        self._meta = {
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.started)),
            "root": str(self.dir),
            "fps": self.fps,
            "max_frames": self.max_frames,
            "extra": dict(extra_meta or {}),
        }
        self._write_meta()

    # -- 基础 -----------------------------------------------------------
    @property
    def rel(self) -> float:
        return time.monotonic() - self._t0

    def _write_meta(self) -> None:
        with self._lock:
            meta = dict(self._meta)
            meta.update({
                "frames": len(self.frames),
                "events": len(self.events),
                "frame_files": [f["file"] for f in self.frames],
            })
            tmp = self.dir / "meta.json.tmp"
            tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.dir / "meta.json")

    # -- 帧 -------------------------------------------------------------
    def save_frame(self, frame: np.ndarray, meta: Optional[dict] = None) -> Optional[int]:
        """落盘一帧，返回帧序号（超过 max_frames 时返回 None）。"""
        with self._lock:
            if len(self.frames) >= self.max_frames:
                return None
            idx = len(self.frames)
            fname = f"{idx:06d}.jpg"
            path = self.frames_dir / fname
            ok, buf = cv2.imencode(".jpg", _to_bgr(frame), [int(cv2.IMWRITE_JPEG_QUALITY), self.quality])
            if not ok:
                return None
            path.write_bytes(buf.tobytes())
            rel = round(self.rel, 3)
            self.frames.append({
                "i": idx,
                "file": f"frames/{fname}",
                "rel": rel,
                "t": round(time.time(), 3),
                "meta": dict(meta or {}),
            })
            self._last_idx = idx
            self._emit_locked("frame", {"file": f"frames/{fname}"}, frame_idx=idx)
        return idx

    def push_ring(self, frame: np.ndarray, meta: Optional[dict] = None) -> None:
        """把帧塞进滚动环（只编码不落盘；便宜，适合每帧都做）。"""
        data = _jpeg(frame, self.quality)
        if data is None:
            return
        with self._lock:
            self.ring.append((round(self.rel, 3), data, dict(meta or {})))

    # -- 事件 -----------------------------------------------------------
    def _emit_locked(self, kind: str, data: dict, frame_idx: Optional[int] = None) -> dict:
        rec = {
            "t": round(time.time(), 3),
            "rel": round(self.rel, 3),
            "kind": kind,
            "frame": self._last_idx if frame_idx is None else frame_idx,
            "data": data,
        }
        self.events.append(rec)
        try:
            self._fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fp.flush()
        except Exception:                    # noqa: BLE001
            pass
        return rec

    def event(self, kind: str, data: dict) -> None:
        """由 dbg 事件总线调用（``attach()`` 里挂的 sink）。"""
        with self._lock:
            if kind == "snapshot":
                self._dump_ring_locked(str(data.get("reason", "")))
            self._emit_locked(kind, data)

    # -- 事故快照 -------------------------------------------------------
    def _dump_ring_locked(self, reason: str) -> int:
        """把滚动环里的帧按时间顺序补写成正式帧（事故前 N 帧）。"""
        saved = 0
        for rel, data, meta in list(self.ring):
            with self._lock:
                if len(self.frames) >= self.max_frames:
                    break
                idx = len(self.frames)
                fname = f"{idx:06d}.jpg"
                (self.frames_dir / fname).write_bytes(data)
                self.frames.append({
                    "i": idx,
                    "file": f"frames/{fname}",
                    "rel": rel,
                    "t": round(time.time(), 3),
                    "meta": {**dict(meta or {}), "snapshot": reason},
                })
                self._last_idx = idx
            saved += 1
        self.ring.clear()
        return saved

    def snapshot(self, reason: str) -> int:
        with self._lock:
            return self._dump_ring_locked(reason)

    # -- 采样线程 -------------------------------------------------------
    def start_sampling(self, gate, meta_fn=None) -> None:
        """后台按 ``fps`` 从 gate 取帧落盘（**这是唯一取帧的线程**，gate 保证串行）。"""
        if self._sampler is not None:
            return
        interval = 1.0 / self.fps

        def _loop() -> None:
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    frame = gate.grab()
                    if frame is not None:
                        meta = meta_fn() if meta_fn else None
                        # 环形缓存每帧都进（便宜），落盘按 fps 控制
                        self.push_ring(frame, meta)
                        self.save_frame(frame, meta)
                except Exception:            # noqa: BLE001
                    pass
                self._stop.wait(max(0.05, interval - (time.monotonic() - t0)))

        self._sampler = threading.Thread(target=_loop, name="dbg-sampler", daemon=True)
        self._sampler.start()

    # -- 收尾 -----------------------------------------------------------
    def close(self) -> dict:
        self._stop.set()
        if self._sampler is not None:
            self._sampler.join(timeout=3.0)
        with self._lock:
            self._meta["ended_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self._meta["duration_s"] = round(self.rel, 1)
            try:
                self._fp.close()
            except Exception:                # noqa: BLE001
                pass
            self._write_meta()
            return {
                "dir": str(self.dir),
                "frames": len(self.frames),
                "events": len(self.events),
                "duration_s": round(self.rel, 1),
            }
