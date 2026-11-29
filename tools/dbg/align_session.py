# -*- coding: utf-8 -*-
"""会话对齐工具：把「帧 / 判据分数 / decision 时间线」摆到一张表上，
并自动标出 **SILENT_WINDOW**（判据为真，但那段时间没有任何 decision）。

由来 2026-11-29 13:1x~13:2x：
    作者两次说「从怪旁边插肩而过」，日志里却只有「名牌=False / 探针无反应」。
    手工做"帧 ↔ decision"对齐才发现：
        r71：+7.1s orient → **+22.7s 才第一个 decision**（静默 15.6s）
             而帧 14/20/21/22/25 的名牌分是 0.93~0.94 ⇒ 怪在那段时间从旁边过去了。
    这个工具把该做法固化成一条命令，以后任何"明明在眼前却没反应"都能 1 分钟定位。

用法：
    python tools/dbg/align_session.py <session目录> [--roi 名牌] [--silent 3]

判据说明：
    默认用 `assets/m7a/images/du_4k/nameplate_bar.png` 在顶部 14% 做灰度匹配，
    分数 >= 0.80 视为"屏幕上有敌人名牌"。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

TPL = ROOT / "assets" / "m7a" / "images" / "du_4k" / "nameplate_bar.png"
ROI_H = 0.14
THRESHOLD = 0.80


def score_frame(img) -> float:
    tpl = cv2.imread(str(TPL), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return 0.0
    h = img.shape[0]
    g = cv2.cvtColor(img[0:int(h * ROI_H), :], cv2.COLOR_BGR2GRAY)
    if tpl.shape[0] >= g.shape[0] or tpl.shape[1] >= g.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED).max())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--silent", type=float, default=3.0, help="静默阈值（秒）")
    args = ap.parse_args()

    sess = Path(args.session)
    if not sess.is_absolute():
        sess = ROOT / sess
    evf = sess / "events.jsonl"
    if not evf.is_file():
        print(f"  X 找不到 {evf}")
        return 1

    rows = [json.loads(l) for l in evf.read_text(encoding="utf-8").splitlines() if l.strip()]
    t0 = rows[0]["t"]
    frames: list[tuple[float, int, str]] = []
    decisions: list[tuple[float, str, str]] = []
    for r in rows:
        dt = r["t"] - t0
        d = r.get("data") or {}
        if r.get("kind") == "frame":
            f = d.get("file", "")
            num = int("".join(c for c in Path(f).stem if c.isdigit()) or 0)
            frames.append((dt, num, f))
        elif r.get("kind") == "decision":
            decisions.append((dt, d.get("gate", ""), str({k: v for k, v in d.items() if k != "gate"})[:70]))
        elif r.get("kind") == "state":
            pass

    scores: list[tuple[float, int, float]] = []
    for dt, num, f in frames:
        p = sess / f
        if not p.is_file():
            continue
        img = cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        scores.append((dt, num, score_frame(img)))

    hits = [(dt, num, s) for dt, num, s in scores if s >= THRESHOLD]
    print(f"  session: {sess.name}   帧 {len(scores)}   名牌命中 {len(hits)}（阈值 {THRESHOLD}）")

    print("  ---- decision 时间线 ----")
    for dt, gate, info in decisions:
        print(f"   +{dt:6.1f}s {gate:20} {info}")
    if not decisions:
        print("   （没有 decision）")

    print("  ---- 静默期检查 ----")
    bad = 0
    dts = [d[0] for d in decisions]
    for dt, num, s in hits:
        prev = max([x for x in dts if x <= dt], default=None)
        nxt = min([x for x in dts if x > dt], default=None)
        gap_prev = (dt - prev) if prev is not None else 999
        gap_next = (nxt - dt) if nxt is not None else 999
        if min(gap_prev, gap_next) > args.silent:
            bad += 1
            print(f"   SILENT_WINDOW 帧{num} t=+{dt:.1f}s 名牌 {s:.3f}"
                  f"  前后 {gap_prev:.1f}s / {gap_next:.1f}s 无 decision")
    if bad == 0:
        print("   OK 没发现静默期（名牌出现时附近都有 decision 处理）")
    else:
        print(f"   ⚠ 共 {bad} 帧落在静默期 ⇒ 有目标却没有代码在处理")
    return 0


if __name__ == "__main__":
    sys.exit(main())
