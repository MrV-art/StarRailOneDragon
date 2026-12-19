import io, json, os, re, shutil, sys
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import badges as BG

def load(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)

out_dir = os.path.join(R, "tests", "data", "badge_book", "frames"); os.makedirs(out_dir, exist_ok=True)
set_dir = os.path.join(R, "tests", "data", "sets", "badge_book"); os.makedirs(set_dir, exist_ok=True)
samples = []
# fixture
src = os.path.join(R, "tests", "data", "badge_book_frame.jpg")
dst = os.path.join(out_dir, "pos_fixture_badge_book_frame.jpg"); shutil.copyfile(src, dst)
samples.append({"file": "tests/data/badge_book/frames/" + os.path.basename(dst), "truth": "badge_book", "src": "tests/data/badge_book_frame.jpg"})
d = json.load(open(R + r"\tests\data\sets\choice_title\samples.json", encoding="utf-8"))
smp = d["samples"] if isinstance(d, dict) else d
fr = []
for x in smp:
    m = re.search(r"帧 (\d{8})/(\d+_\d+)\.jpg", x.get("source", ""))
    if m: fr.append((m.group(1), m.group(2)))
fr = sorted(set(fr))
pos = 0; neg = 0
for day, fn in fr:
    p = os.path.join(R, "debug", "frames", day, fn + ".jpg")
    im = load(p)
    if im is None: continue
    h = BG.find_badges(im)
    if h:
        if pos >= 8: continue
        pos += 1
        dst = os.path.join(out_dir, "pos_%s_%s.jpg" % (day, fn))
        shutil.copyfile(p, dst)
        samples.append({"file": "tests/data/badge_book/frames/" + os.path.basename(dst), "truth": "badge_book", "src": fn})
    else:
        if neg >= 14: continue
        neg += 1
        dst = os.path.join(out_dir, "neg_%s_%s.jpg" % (day, fn))
        shutil.copyfile(p, dst)
        samples.append({"file": "tests/data/badge_book/frames/" + os.path.basename(dst), "truth": "none", "src": fn})
spec = {"name": "badge_book", "kind": "detector", "detector": "badge_book", "threshold": 0.5,
        "note": "「未见图鉴」黄书圆标（生产 `badges.find_badges`：圆掩码 TM_CCORR_NORMED 阈值 0.95）"}
io.open(os.path.join(set_dir, "badge_book.set.json"), "w", encoding="utf-8").write(json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
print("samples", len(samples), "pos", sum(1 for x in samples if x["truth"] == "badge_book"), "neg", sum(1 for x in samples if x["truth"] == "none"))
