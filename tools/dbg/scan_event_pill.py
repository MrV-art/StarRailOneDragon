import io, re, sys, os, glob, json
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
pat_opt = re.compile(r"事件页是\*\*选项页\*\*")
pat_fr = re.compile(r"\[帧 (\d+)_(\d+)\.jpg\]")
pat_ts = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})")
rows = []
for f in glob.glob(os.path.expandvars(r"%TEMP%\cont_run*.log")):
    lines = io.open(f, encoding="utf-8", errors="replace").read().split("\n")
    for i, ln in enumerate(lines):
        if not pat_opt.search(ln): continue
        t = pat_ts.match(ln)
        if not t: continue
        # look forward for the first frame line
        for j in range(i, min(len(lines), i+12)):
            m = pat_fr.search(lines[j])
            if m:
                rows.append({"log": os.path.basename(f), "t": ln[:23], "day": t.group(1)+t.group(2)+t.group(3),
                             "frame": m.group(1)+"_"+m.group(2), "dt_lines": j-i})
                break
uniq = {}
for r in rows: uniq.setdefault(r["frame"], r)
print("lines", len(rows), "unique", len(uniq))
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import event_select as ES
res = []
for fr in list(uniq.values())[:40]:
    p = os.path.join(R, "debug", "frames", fr["day"], fr["frame"] + ".jpg")
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None: continue
    pil = ES.find_confirm_pill(img)
    res.append(dict(fr, pill=(pil is not None)))
print("checked", len(res), "pill hits", sum(1 for r in res if r["pill"]))
print([r["frame"] for r in res[:8]], [r["pill"] for r in res[:8]])
json.dump(res, open(R + r"\debug\event_pill_neg_scan.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
