"""事故复盘：把一堆历史帧当成一次 session，逐帧跑**现有判据**，产出一个可回放的 session。

用途（M0 验收第 2 条）：像"门闪一下就丢"这类事故，以前只能靠日志猜；现在把当时录到的帧
喂进来，一条命令就能得到「每帧：门框有没有 / 校验过没过 / F 提示分多少 / 阶段文字」的表格
+ 一个能拖动查看的回放页，10 分钟内定位到具体帧并指出是哪条判据错。

用法::

    python tools\\dbg\\postmortem.py --frames debug\\rec4k --name rec4k
    python tools\\dbg\\postmortem.py --frames debug\\quad --name quad --no-ocr
    python tools\\dbg\\cli.py replay            # 打开最新 session 的回放页

判据说明（verdict）
------------------
* ``被校验拒绝``      —— YOLO 检到框，但 ``_door_box`` 的几何校验没过（尺寸/宽高比）
* ``有门框但无F提示``  —— 校验通过、但画面中下方没有 F 提示 ⇒ 典型"装饰门"假阳性
* ``门+F提示(可进)``   —— 校验通过且 F 提示命中（这才是真出口）
* ``无门框``          —— YOLO 没给任何框
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

import dbg  # noqa: E402
from dbg.session import SessionRecorder  # noqa: E402

ROOT_IMAGES = PROJECT / "assets" / "m7a" / "images" / "screen" / "divergent_universe"


def _load_tpl(name: str):
    p = ROOT_IMAGES / name
    if not p.is_file():
        return None
    return cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)


def _score(gray: np.ndarray, tpl, crop) -> float:
    """在 crop（比例）区域内做模板匹配，返回最高分。"""
    if tpl is None:
        return 0.0
    h, w = gray.shape
    x1, y1 = int(w * crop[0]), int(h * crop[1])
    x2, y2 = x1 + int(w * crop[2]), y1 + int(h * crop[3])
    region = gray[max(0, y1):y2, max(0, x1):x2]
    if region.size == 0 or region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
    return float(cv2.minMaxLoc(res)[1])


def analyze(frames_dir: Path, name: str, limit: int = 200, do_ocr: bool = True) -> Path:
    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    files = sorted(list(frames_dir.glob("*.png")) + list(frames_dir.glob("*.jpg")))[:limit]
    if not files:
        raise SystemExit(f"{frames_dir} 里没有帧")
    print(f"  待分析 {len(files)} 帧（{frames_dir}）")

    f_tpl = _load_tpl("f.png")
    icon_tpl = _load_tpl("door.png")
    du = DivergentUniverse()

    sess = SessionRecorder(PROJECT / "debug" / "sessions", name=f"postmortem-{name}",
                           fps=0.0, max_frames=limit + 10,
                           extra_meta={"note": f"事故复盘：{frames_dir}", "source": str(frames_dir)})
    stats: Counter = Counter()
    rows = []
    t0 = time.monotonic()
    for i, p in enumerate(files):
        img = cv2.imread(str(p))
        if img is None:
            continue
        if img.shape[1] != 1920 or img.shape[0] != 1080:
            img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
        auto._set_screenshot_for_test(img, pos=(0, 0))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        try:
            raw = du.detect_random_door()
        except Exception:                    # noqa: BLE001
            raw = None
        ok_box = runner._door_box(du)
        f_score = _score(gray, f_tpl, runner.DOOR_F_CROP)
        icon_score = _score(gray, icon_tpl, runner.DOOR_ICON_CROP)
        stage = runner._stage_text() if do_ocr else ""

        if raw is None:
            verdict = "无门框"
        elif ok_box is None:
            verdict = "被校验拒绝"
        elif f_score >= 0.9:
            verdict = "门+F提示(可进)"
        else:
            verdict = "有门框但无F提示"
        stats[verdict] += 1

        boxes = []
        if raw:
            (x1, y1), (x2, y2) = raw
            boxes.append([int(x1), int(y1), int(x2), int(y2)])
        ok = verdict in ("门+F提示(可进)", "有门框但无F提示")
        _idx = sess.save_frame(img, meta={"src": p.name, "verdict": verdict})
        sess.event("detect", {
            "name": "door",
            "ok": ok,
            "boxes": boxes,
            "scores": [round(f_score, 3)],
            "verdict": verdict,
            "note": f"{p.name} 门框={'有' if raw else '无'} 校验={'过' if ok_box else '未过'} "
                    f"f={f_score:.2f} icon={icon_score:.2f}",
            "f_score": round(f_score, 3),
            "icon_score": round(icon_score, 3),
            "stage": stage,
            "src": p.name,
        })
        rows.append((p.name, verdict, f_score, icon_score))
        if (i + 1) % 20 == 0:
            print(f"   已处理 {i + 1}/{len(files)}（{time.monotonic() - t0:.0f}s）")
    info = sess.close()
    try:
        from dbg.replay import build_replay

        info["replay"] = str(build_replay(sess.dir))
    except Exception as exc:                 # noqa: BLE001
        info["replay_error"] = str(exc)

    print("\n  === 判据分布 ===")
    for k, v in stats.most_common():
        print(f"   {k:<16} {v} 帧")
    print("\n  === 值得看的帧（被拒 / 有框无F）===")
    shown = 0
    for nm, verdict, fs, isc in rows:
        if verdict in ("被校验拒绝", "有门框但无F提示") and shown < 12:
            print(f"   {nm:<14} {verdict:<14} f={fs:.2f} icon={isc:.2f}")
            shown += 1
    if shown == 0:
        print("   （没有可疑帧）")
    print(f"\n  session: {info}")
    print(f"  回放页: {info.get('replay')}")
    print(f"  用时 {time.monotonic() - t0:.0f}s")
    return sess.dir


def main() -> int:
    ap = argparse.ArgumentParser(description="事故复盘：历史帧 → 可回放 session")
    ap.add_argument("--frames", required=True, help="帧目录（png/jpg）")
    ap.add_argument("--name", default="case", help="session 名字后缀")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--no-ocr", action="store_true", help="跳过阶段文字 OCR（快很多）")
    args = ap.parse_args()
    analyze(Path(args.frames), args.name, limit=args.limit, do_ocr=not args.no_ocr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
