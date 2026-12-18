# -*- coding: utf-8 -*-
"""扫描所有 station_select 帧：逐槽位 = 站点卡图标分类（独立真值）+ 卡名带 OCR 文本。

输出 debug/station_text_scan.json（给 build_station_name_sets.py 建「站点卡名字」识别集）。

用法：python tools/dbg/scan_station_text.py
"""
import io
import json
import os
import re
import sys
import glob

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from sr_od.app.div_uni.m7a_port import runner as R  # noqa: E402
from sr_od.app.div_uni.m7a_port import recog_sets as S  # noqa: E402
from sr_od.app.div_uni.m7a_port import station_policy as SP  # noqa: E402

TEMP = os.environ["TEMP"]
pat = re.compile(r"flow#\d+ \S+ 界面=station_select .*\[帧 (\S+?\.jpg)\]")
frames = []
for f in sorted(glob.glob(os.path.join(TEMP, "cont_run*.log"))):
    for line in io.open(f, encoding="utf-8", errors="replace"):
        m = pat.search(line)
        if m:
            day = line[:10].replace("-", "")   # "2026-12-18 20:47:03" → 20261218
            frames.append((day, m.group(1)))
frames = sorted(set(frames))
print("frames:", len(frames), flush=True)

specs = S.load_sets("tests/data/sets/station")
names = list(SP.ALL_STATIONS)
out = []
for k, (day, fn) in enumerate(frames):
    p = os.path.join(REPO, "debug", "frames", day, fn)
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        print("MISSING", day, fn, flush=True)
        continue
    R._OBS["rows"] = None
    try:
        rows = R._ocr_frame_norm(img)
    except Exception as exc:  # noqa: BLE001
        rows = []
        print("OCR-ERR", fn, exc, flush=True)
    h, w = img.shape[:2]
    for si, cx in enumerate((0.366, 0.500, 0.634)):
        x0 = int((cx - 0.04) * w)
        x1 = int((cx + 0.04) * w)
        y0 = int(0.47 * h)
        y1 = int(0.612 * h)
        win = img[y0:y1, x0:x1]
        r = S.classify(win, specs)
        trows = [(t, round(rx, 3), round(ry, 3)) for (t, rx, ry) in rows
                 if abs(rx - cx) <= 0.09 and 0.635 <= ry <= 0.82]
        text = " | ".join(t for (t, _x, _y) in trows)
        pred = None
        nt = text.replace(" ", "")
        for nm in names:
            if nm and nm in nt:
                pred = nm
                break
        out.append({"day": day, "frame": fn, "slot": si, "cx": cx,
                    "icon": r["label"], "icon_best": r["best"],
                    "icon_score": round(float(r["score"]), 3),
                    "text": text, "text_rows": [[t, x, y] for (t, x, y) in trows],
                    "text_pred": pred})
    if (k + 1) % 20 == 0:
        print("progress", k + 1, "/", len(frames), flush=True)

with io.open(os.path.join(REPO, "debug", "station_text_scan.json"), "w", encoding="utf-8") as fp:
    json.dump(out, fp, ensure_ascii=False)

# ---- 统计 ----
slot_has_icon = [o for o in out if o["icon"] != "none"]
print("slots total", len(out), "icon!=none", len(slot_has_icon), flush=True)
agree = [o for o in slot_has_icon if o["text_pred"] is not None and o["text_pred"] == o["icon"].replace("station_", "")]
print("icon ok & text agrees", len(agree), flush=True)
from collections import Counter
mism = [o for o in slot_has_icon if not (o["text_pred"] and o["text_pred"] == o["icon"].replace("station_", ""))]
print("mismatches", len(mism), flush=True)
for o in mism[:25]:
    print("  MIS %-28s %-18s icon=%-14s text=%r" % (o["frame"], o["day"], o["icon"], o["text"])[:150], flush=True)
print("text None but icon set:", sum(1 for o in slot_has_icon if o["text_pred"] is None), flush=True)
print("ALLDONE", flush=True)
