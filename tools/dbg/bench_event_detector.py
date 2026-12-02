# -*- coding: utf-8 -*-
"""B 验证：`divergent.onnx`(door/event) vs 我们的模板 —— 多尺度 + 多角度bench。

用法：
    python tools/dbg/bench_event_detector.py            # 跑全部
    python tools/dbg/bench_event_detector.py --frames   # 只跑实机帧

输出：每张图的检出（类别/分数/框），并把画框图存到 debug/shots/bench/。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import cv2                      # noqa: E402
import numpy as np              # noqa: E402
import onnxruntime as ort       # noqa: E402

MODEL = ROOT / "assets" / "m7a" / "model" / "divergent.onnx"
ARTS = ROOT / "assets" / "du" / "events" / "clean"
OUT = ROOT / "debug" / "shots" / "bench"
FRAMES = ROOT / "debug" / "frames" / "20261202"

NAMES = {0: "door", 1: "event"}


def load_session():
    return ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def detect(sess, bgr, conf=0.25):
    """YOLO end2end：输入 640x640，输出 [1,300,6] = (x1,y1,x2,y2,score,cls)。"""
    h, w = bgr.shape[:2]
    r = min(640 / w, 640 / h)
    nw, nh = int(round(w * r)), int(round(h * r))
    img = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
    px, py = (640 - nw) // 2, (640 - nh) // 2
    canvas[py:py + nh, px:px + nw] = img
    blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    blob = blob.transpose(2, 0, 1)[None]
    out = sess.run(None, {sess.get_inputs()[0].name: blob})[0][0]
    boxes = []
    for row in out:
        x1, y1, x2, y2, score, cls = [float(v) for v in row[:6]]
        if score < conf:
            continue
        # 还原到原图坐标
        gx1 = (x1 - px) / r
        gy1 = (y1 - py) / r
        gx2 = (x2 - px) / r
        gy2 = (y2 - py) / r
        boxes.append((int(gx1), int(gy1), int(gx2), int(gy2), round(score, 3), NAMES.get(int(cls), str(int(cls)))))
    return boxes


def draw(bgr, boxes, path: Path, title: str = ""):
    vis = bgr.copy()
    for (x1, y1, x2, y2, s, c) in boxes:
        col = (0, 255, 0) if c == "event" else (255, 160, 0)
        cv2.rectangle(vis, (x1, y1), (x2, y2), col, 4)
        cv2.putText(vis, f"{c} {s:.2f}", (x1 + 6, max(28, y1 - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 3, cv2.LINE_AA)
    if title:
        cv2.putText(vis, title, (20, vis.shape[0] - 24), cv2.FONT_HERSHEY_SIMPLEX,
                    1.1, (255, 255, 255), 3, cv2.LINE_AA)
    OUT.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", vis)
    if ok:
        buf.tofile(str(path))


def variants(art_bgr):
    """把 art 图放到 1920x1080 暗背景上，做多尺度 / 多旋转（模拟世界里的倾斜摆放）。"""
    H, W = 1080, 1920
    out = []
    for scale in (0.35, 0.5, 0.7, 1.0):
        for ang in (0, -12, 12, -25, 25):
            h, w = art_bgr.shape[:2]
            nh, nw = int(h * scale), int(w * scale)
            if nh < 40 or nw < 40:
                continue
            im = cv2.resize(art_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
            canvas = np.full((H, W, 3), 26, dtype=np.uint8)
            cx, cy = W // 2, H // 2
            M = cv2.getRotationMatrix2D((nw / 2, nh / 2), ang, 1.0)
            im2 = cv2.warpAffine(im, M, (nw, nh), borderValue=(26, 26, 26))
            x0, y0 = cx - nw // 2, cy - nh // 2
            canvas[y0:y0 + nh, x0:x0 + nw] = im2
            out.append((f"s{scale:.2f}_a{ang:+d}", canvas))
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", action="store_true", help="只跑实机帧")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--limit", type=int, default=6, help="每个类别最多跑几种变体")
    args = ap.parse_args()

    sess = load_session()
    OUT.mkdir(parents=True, exist_ok=True)

    print("  === ① 实机帧（今天 4K 帧，含油画事件/紫色事件）===")
    frames = sorted(FRAMES.glob("*.jpg"))
    if not frames:
        print("     （今天没有存证帧）")
    hits = 0
    tot = 0
    for p in frames[-14:]:
        img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        bs = detect(sess, img, args.conf)
        tot += 1
        ev = [b for b in bs if b[5] == "event"]
        if ev:
            hits += 1
        print(f"    {p.name}: door={len([b for b in bs if b[5]=='door'])} event={len(ev)}"
              f"{('  最高分 ' + str(max(b[4] for b in ev))) if ev else ''}")
        if ev:
            draw(img, bs, OUT / f"frame_{p.stem}.png", p.name)
    print(f"    ⇒ {hits}/{tot} 帧检出 event")

    if args.frames:
        print("  结果：PASS（只跑帧）" if hits else "  结果：WARN（帧里都没检出 event）")
        return 0

    print("  === ② 我们的 art 素材（多尺度 × 多角度，模拟世界倾斜摆放）===")
    arts = sorted(ARTS.glob("ev_*.png"))[: 41]
    for ap_ in arts:
        art = cv2.imdecode(np.fromfile(str(ap_), dtype=np.uint8), cv2.IMREAD_COLOR)
        if art is None:
            continue
        vs = variants(art)
        ok = 0
        best = 0.0
        for name, canvas in vs:
            bs = detect(sess, canvas, args.conf)
            ev = [b for b in bs if b[5] == "event"]
            if ev:
                ok += 1
                best = max(best, max(b[4] for b in ev))
        print(f"    {ap_.name:12s} 变体 {len(vs):2d}：检出 {ok:2d} 个  最高分 {best:.2f}")
        # 只给第一个 art 存几张示意图
        if ap_.name in ("ev_0015.png", "ev_0001.png"):
            for name, canvas in vs[: args.limit]:
                bs = detect(sess, canvas, args.conf)
                draw(canvas, bs, OUT / f"art_{ap_.stem}_{name}.png", f"{ap_.stem} {name}")
    print("  结果：见上方每张 art 的检出率")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
