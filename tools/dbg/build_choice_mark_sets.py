# -*- coding: utf-8 -*-
"""建「选择页卡标记」识别集（第十三组）：卡面右上角 图鉴未收集(米黄圆标) / 绿标 / 无。

输入：debug/choice_mark_scan.json（scan 脚本产：day/frame/slot/tier/green）
真值：tier>=1 ⇒ choice_badge；green>=GREEN_MIN_RATIO ⇒ choice_green；否则 none。
     人眼过 contact sheet（debug/shots/choice_mark_{badge,green,none}_sheet.jpg）
     确认：badge 组每张右上角都有圆书徽章；green 组都有绿色圆环；none 组都没有。
样本 = 整张卡的裁片（choice.card_rects 的 rect），detector 在这个裁片上跑
      `mark_tier(card, (0,0,w,h))` / `green_ratio(card, (0,0,w,h))`（MARK_ROI 是相对卡的）。
"""
from __future__ import annotations

import io
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "src"))


def main() -> int:
    import cv2
    import numpy as np
    from sr_od.app.div_uni.m7a_port import choice as CH

    scan = json.load(io.open(os.path.join(REPO, "debug", "choice_mark_scan.json"),
                             encoding="utf-8"))
    out_dir = os.path.join(REPO, "tests", "data", "choice_marks", "cards")
    os.makedirs(out_dir, exist_ok=True)
    set_dir = os.path.join(REPO, "tests", "data", "sets", "choice_mark")
    os.makedirs(set_dir, exist_ok=True)

    cache = {}
    samples = []
    n_b = n_g = n_n = 0
    for r in scan:
        key = (r["day"], r["frame"])
        if key not in cache:
            cache[key] = cv2.imdecode(
                np.fromfile(os.path.join(REPO, "debug", "frames", r["day"], r["frame"] + ".jpg"),
                            dtype=np.uint8), cv2.IMREAD_COLOR)
        img = cache[key]
        if img is None:
            continue
        rects = CH.card_rects(img)
        if not (0 <= r["slot"] < len(rects)):
            continue
        x1, y1, x2, y2 = rects[r["slot"]]
        card = img[y1:y2, x1:x2]
        if r["tier"] >= 1:
            truth, tag = "choice_badge", "badge"
            n_b += 1
        elif r["green"] >= CH.GREEN_MIN_RATIO:
            truth, tag = "choice_green", "green"
            n_g += 1
        else:
            if n_n >= 24:
                continue
            truth, tag = "none", "none"
            n_n += 1
        name = "%s_%s_s%d_%s.jpg" % (tag, r["day"], r["slot"], r["frame"])
        dst = os.path.join(out_dir, name)
        cv2.imencode(".jpg", card, [int(cv2.IMWRITE_JPEG_QUALITY), 92])[1].tofile(dst)
        samples.append({"file": "tests/data/choice_marks/cards/" + name,
                        "truth": truth, "src": r["frame"], "slot": r["slot"]})

    for nm, det in (("choice_badge", "choice_badge"), ("choice_green", "choice_green")):
        spec = {"name": nm, "kind": "detector", "detector": det, "threshold": 0.5,
                "note": "选择页卡面右上角标记（委托 choice.%s；输入=整张卡的裁片）" %
                        ("mark_tier" if nm == "choice_badge" else "green_ratio")}
        io.open(os.path.join(set_dir, nm + ".set.json"), "w", encoding="utf-8").write(
            json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
    io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(
        json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
    print("sets 2 | samples %d (badge %d / green %d / none %d)" % (
        len(samples), n_b, n_g, n_n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
