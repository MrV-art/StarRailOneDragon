import io, json, os, re, sys
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import badges as BG
def load(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
# 1) fixture frame
img = load(os.path.join(R, "tests", "data", "badge_book_frame.jpg"))
print("badge_book_frame:", img.shape if img is not None else None, "hits:", BG.find_badges(img))
# 2) choice frames: how many have badges?
d = json.load(open(R + r"\tests\data\sets\choice_title\samples.json", encoding="utf-8"))
smp = d["samples"] if isinstance(d, dict) else d
fr = set()
for x in smp:
    m = re.search(r"帧 (\d{8})/(\d+_\d+)\.jpg", x.get("source", ""))
    if m: fr.add((m.group(1), m.group(2)))
print("choice frames", len(fr))
hits = []
for day, fn in sorted(fr):
    p = os.path.join(R, "debug", "frames", day, fn + ".jpg")
    im = load(p)
    if im is None: continue
    h = BG.find_badges(im)
    if h: hits.append((day, fn, len(h), h[:3]))
print("choice frames with badge:", len(hits))
for h in hits[:12]: print(h[0], h[1], h[2], h[3])
