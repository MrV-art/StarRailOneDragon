"""下载差分宇宙事件**官方原图**（StarRailRes, AGPL-3.0），绕开截图/OCR。

作者 2026-11-27 19:0x 结论：知识库标注「事件图片存在共用情况」（66 个事件共用一张通用图），
所以"按画面去重事件"是错的；官方 JSON 里有权威的 名字→图片 映射，直接下载即可。

用法::

    python tools\\dbg\\fetch_official_event_art.py                 # 下全部 93 张（缩到 480px）
    python tools\\dbg\\fetch_official_event_art.py --max 480 --only index

产物
----
``assets/du/events_official/<图片名>.png`` + ``index.json``（图片名 → 使用该图的事件名）
``assets/du/event_name_image_official.json``（事件名 → 图片，来自 StarRailRes JSON）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
EVENTS_JSON = PROJECT / "assets" / "du" / "simulated_events.json"
OUT = PROJECT / "assets" / "du" / "events_official"
RAW = "https://raw.githubusercontent.com/Mar-7th/StarRailRes/master/"


def main() -> int:
    ap = argparse.ArgumentParser(description="下载官方事件图")
    ap.add_argument("--max", type=int, default=480, help="长边上限（像素）")
    ap.add_argument("--only", default="", help="只下这些图片名（逗号分隔）")
    args = ap.parse_args()

    import cv2
    import numpy as np

    if not EVENTS_JSON.is_file():
        print(f"  ✗ 缺少 {EVENTS_JSON}（先用 curl 下载 index_new/cn/simulated_events.json）")
        return 2
    d = json.loads(EVENTS_JSON.read_text(encoding="utf-8"))
    imgs = {}
    for v in d.values():
        if v.get("type") == "事件" and v.get("image"):
            imgs.setdefault(v["image"], []).append(v.get("name"))
    if args.only:
        want = {x.strip() for x in args.only.split(",")}
        imgs = {k: v for k, v in imgs.items() if Path(k).stem in want}
    OUT.mkdir(parents=True, exist_ok=True)
    ok = fail = 0
    for img, names in sorted(imgs.items()):
        try:
            with urllib.request.urlopen(RAW + img, timeout=60) as r:
                raw = r.read()
        except Exception as exc:             # noqa: BLE001
            print(f"  ✗ {img}: {type(exc).__name__}")
            fail += 1
            continue
        im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
        if im is None:
            fail += 1
            continue
        h, w = im.shape[:2]
        if max(h, w) > args.max:
            s = args.max / max(h, w)
            im = cv2.resize(im, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        okk, buf = cv2.imencode(".png", im)
        if okk:
            (OUT / f"{Path(img).stem}.png").write_bytes(buf.tobytes())
            ok += 1
        else:
            fail += 1
        time.sleep(0.1)
    (OUT / "index.json").write_text(json.dumps(
        {"count": ok, "note": "官方原图（StarRailRes AGPL-3.0），键=图片名，值=用该图的事件名",
         "items": {Path(k).stem: v for k, v in imgs.items()}}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"  完成：成功 {ok} / 失败 {fail} → {OUT}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
