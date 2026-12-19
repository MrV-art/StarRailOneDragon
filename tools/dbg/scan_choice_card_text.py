# -*- coding: utf-8 -*-
"""扫描选择页诊断帧（diag_card1_*.jpg）：OCR → 卡名带 / 描述带 / 命途带。"""
import os
import sys
import glob
import json
import re
import io

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src"))
os.chdir(R)

import cv2
import numpy as np
from sr_od.app.div_uni.m7a_port import runner as Rr

FILES = sorted(glob.glob(r"D:\debug_shots\choice_samples\diag_card1_*.jpg"))
print("files:", len(FILES), flush=True)
out = []
for i, p in enumerate(FILES):
    if i % 3:
        continue
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        continue
    Rr._OBS["rows"] = None
    try:
        rows = Rr._ocr_frame_norm(img)
    except Exception as e:
        print("ocr err", p, e, flush=True)
        continue
    rec = {"file": os.path.basename(p), "rows": [[t, round(float(x), 3), round(float(y), 3)] for t, x, y in rows]}
    out.append(rec)
    if i % 30 == 0:
        print("done", i, flush=True)

dst = os.path.join(R, "debug", "choice_card_scan.json")
io.open(dst, "w", encoding="utf-8").write(json.dumps({"files": out}, ensure_ascii=False)[:0] or json.dumps({"files": out}, ensure_ascii=False))
print("saved", dst, len(out), flush=True)
