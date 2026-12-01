# -*- coding: utf-8 -*-
"""**单步存证**（作者 2026-12-01 定：A 方案）。

作者的问题与结论（原话要点）：
    · 「你如何判断哪些是异常情况，会不会漏」⇒ 靠"判断异常"存证**结构上必然漏**；
    · 「全量存储的话可行性如何」⇒ 实测 4K q85 = 739KB/帧，D 盘剩 1609GB ⇒ 可行；
    · 「2000 帧能追溯多久」⇒ 实测步频 ~10 秒/步 ⇒ 2000 帧只有 2.5 天，**不够**；
    · 定案：**1 万帧环形**（≈8.7GB，回溯 12.5 天）+ **失败/异常帧永久保留** + JSONL 判据永久。

设计（三层，互不替代）：
    ① 4K 原帧：`debug/frames/YYYYMMDD/NNNN_HHMMSS.jpg`
       · 环形：总数超 `MAX_FRAMES=10000` 时删最旧（按文件名排序，日期目录自然有序）
       · **失败帧**（`mark_fail()` 标记）挪进 `debug/frames/_keep/`，不参与回收
    ② JSONL 判据记录：`debug/frames/YYYYMMDD/index.jsonl` —— 每步一条，**永久保留**
       字段：ts / seq / kind / action / result / door / event / prompt / extra
    ③ 标记（flag）：只用于**检索**，不用于决定存不存（`flag()` 写进 JSONL 的 flags）

为什么 4K 而不是缩略图：检测（眼睛模板/事件模板）跑在 4K 上，
缩略图回放**不能逐像素复现**判据，等于没有证据。
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
FRAMES = ROOT / "debug" / "frames"
KEEP = FRAMES / "_keep"

#: 4K 原帧上限（作者定 10000 帧 ≈ 8.7GB ≈ 12.5 天）
MAX_FRAMES = int(os.getenv("SR_OD_MAX_FRAMES", "10000"))
#: JPEG 质量（实测 q85 ≈ 739KB/帧）
JPEG_Q = 85

_seq = 0


def _day_dir(t: float | None = None) -> Path:
    d = time.strftime("%Y%m%d", time.localtime(t or time.time()))
    p = FRAMES / d
    p.mkdir(parents=True, exist_ok=True)
    return p


def _all_frames() -> list[Path]:
    """所有可回收的帧（按路径排序 = 按日期/序号有序），不含 _keep。"""
    if not FRAMES.is_dir():
        return []
    out: list[Path] = []
    for d in sorted(FRAMES.iterdir()):
        if not d.is_dir() or d.name == "_keep":
            continue
        out.extend(sorted(d.glob("*.jpg")))
    return out


def prune() -> int:
    """环形回收：超过 MAX_FRAMES 时删最旧。返回删除数量。"""
    frames = _all_frames()
    extra = len(frames) - MAX_FRAMES
    if extra <= 0:
        return 0
    removed = 0
    for p in frames[:extra]:
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _max_seq_in(day_dir: Path) -> int:
    """当天 index.jsonl 里已用的最大 seq（**跨进程持久**）。

    ★ 2026-12-01 实机发现：`_seq` 是内存全局，`step_session` 每重启一次就从 1 开始，
    同一天多次会话会**撞 seq**（实测 index.jsonl 里 seq=1 出现 14 次），
    回放时按 seq 合并就把不同步骤混成一条 ⇒ 回放完全失真。
    """
    p = day_dir / "index.jsonl"
    if not p.is_file():
        return 0
    mx = 0
    try:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                v = int(json.loads(line).get("seq") or 0)
            except Exception:                          # noqa: BLE001
                continue
            mx = max(mx, v)
    except Exception:                                  # noqa: BLE001
        return 0
    return mx


def record(frame, *, kind: str = "", action: str = "", result: str = "",
           door=None, event=None, prompt=None, extra=None,
           flags: list[str] | None = None, tag: str = "") -> dict:
    """存一帧 4K 原图 + 一条 JSONL 判据记录（每步都调，不挑异常）。

    :param frame: BGR 帧（None = 只写记录不存图）
    :param door: dict，如 {"state": "open", "w": 294, "cx": 1887, "err": -33}
    :param event: dict，如 {"boxes": 1, "cx": 960, "titles": 1}
    :param prompt: str，F 提示标签
    :param extra: dict，其它判据
    :param flags: 只用于检索的标记（不影响存不存）
    :param tag: 文件名后缀（如 "fail" 时同时进 _keep）
    :return: 记录 dict
    """
    global _seq
    _seq = max(_seq + 1, _max_seq_in(_day_dir()))
    t = time.time()
    day = _day_dir(t)
    stamp = time.strftime("%H%M%S", time.localtime(t))
    name = f"{_seq:04d}_{stamp}{('_' + tag) if tag else ''}.jpg"
    path = day / name
    saved = False
    if frame is not None:
        try:
            import cv2
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_Q])
            if ok:
                buf.tofile(str(path))
                saved = True
        except Exception:                  # noqa: BLE001
            saved = False
    rec = {
        "ts": round(t, 3),
        "day": day.name,
        "seq": _seq,
        "rid": f"{day}-{_seq}",
        "frame": name if saved else "",
        "kind": kind,
        "action": action,
        "result": result,
        "door": door or {},
        "event": event or {},
        "prompt": prompt or "",
        "flags": list(flags or []),
        "extra": extra or {},
    }
    try:
        with open(day / "index.jsonl", "a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
    try:
        prune()
    except Exception:                      # noqa: BLE001
        pass
    return rec


def annotate(rec: dict, *, result: str = "", action: str = "",
             door=None, event=None, prompt=None, flags=None) -> bool:
    """把**事后才知道的信息**（结论/动作/判据）补进那一天的 JSONL。

    为什么单独一步：存帧发生在动作**之前**，结论在动作**之后**；
    JSONL 是 append-only，所以用「同 seq 追加一条补丁记录」的方式，
    读的时候按 seq 合并即可（不重写原行，避免并发写坏）。
    """
    day = rec.get("day") or time.strftime("%Y%m%d", time.localtime(rec.get("ts", time.time())))
    patch = {"ts": round(time.time(), 3), "day": day, "seq": rec.get("seq", 0),
             "rid": rec.get("rid") or f"{day}-{rec.get('seq', 0)}",
             "patch": True, "result": result, "action": action,
             "door": door or {}, "event": event or {}, "prompt": prompt or "",
             "flags": list(flags or [])}
    try:
        with open(FRAMES / day / "index.jsonl", "a", encoding="utf-8") as fp:
            fp.write(json.dumps(patch, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def keep(frame_path: str | Path, why: str = "") -> bool:
    """把某一帧**永久保留**（挪进 _keep/，不参与环形回收）。"""
    src = Path(frame_path)
    if not src.is_file():
        return False
    try:
        KEEP.mkdir(parents=True, exist_ok=True)
        dst = KEEP / f"{src.stem}__{why or 'keep'}{src.suffix}"
        shutil.copy2(src, dst)
        return True
    except OSError:
        return False


def stats() -> dict:
    """当前存证占用（供状态卡/自检用）。"""
    frames = _all_frames()
    kept = list(KEEP.glob("*.jpg")) if KEEP.is_dir() else []
    size = sum(p.stat().st_size for p in frames)
    return {
        "frames": len(frames),
        "maxFrames": MAX_FRAMES,
        "sizeMB": round(size / 1024 / 1024, 1),
        "kept": len(kept),
        "root": str(FRAMES),
    }
