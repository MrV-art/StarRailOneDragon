import io, re, sys, os, glob, json
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import ui_flow as UF
from sr_od.app.div_uni.m7a_port import runner as Rn

pat_m = re.compile(r"界面=mask")
pat_fr = re.compile(r"\[帧 (\d+)_(\d+)\.jpg\]")
pat_ts = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) ")
frames = {}
for f in glob.glob(os.path.expandvars(r"%TEMP%\cont_run*.log")):
    for ln in io.open(f, encoding="utf-8", errors="replace"):
        m = pat_fr.search(ln)
        if not m or "mask" not in ln:
            continue
        t = pat_ts.match(ln)
        if not t: continue
        day = t.group(1)+t.group(2)+t.group(3)
        frames.setdefault(m.group(1)+"_"+m.group(2), day)
print("mask frames:", len(frames))
rows = []
for fr, day in list(frames.items())[:60]:
    p = os.path.join(R, "debug", "frames", day, fr + ".jpg")
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None: continue
    Rn._OBS["bgr"] = None; Rn._OBS["rows"] = None; Rn._OBS["active"] = True
    r = Rn._ocr_frame_norm(img)
    cand = UF.mask_candidates(r)
    rows.append({"day": day, "frame": fr, "cands": cand,
                 "rows_in_box": [(t, round(x,3), round(y,3)) for t,x,y in r if 0.15 < x < 0.35 and 0.45 < y < 0.95]})
print("frames OCR'd:", len(rows))
from collections import Counter
c = Counter(x[0] for r in rows for x in r["cands"])
print("candidate names:", c.most_common(15))
print("no-candidate frames:", sum(1 for r in rows if not r["cands"]))
json.dump(rows, open(R + r"\debug\mask_scan.json", "w", encoding="utf-8"), ensure_ascii=False)
