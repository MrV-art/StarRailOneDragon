import io, sys, os, glob, json
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import ui_icons as UI

def load(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
set_dir = os.path.join(R, "tests", "data", "sets", "ui_icon"); os.makedirs(set_dir, exist_ok=True)
pos = {"20261210-082458_menu.jpg": "ui_icon_guide",
       "20261210-082458_guide.jpg": "ui_icon_planet_void",
       "guide_page_4k.jpg": "ui_icon_planet_void"}
samples = []
for fn, truth in pos.items():
    samples.append({"file": "tests/data/" + fn, "truth": truth})
others = sorted(p for p in glob.glob(R + r"\tests\data\*.jpg") + glob.glob(R + r"\tests\data\*.png")
                if os.path.basename(p) not in pos)
neg = 0
for p in others:
    if neg >= 16: break
    im = load(p)
    if im is None or im.shape[1] < 1900: continue
    if UI.find_icon("guide", screen_bgr=im) or UI.find_icon("planet_void", screen_bgr=im): continue
    samples.append({"file": "tests/data/" + os.path.basename(p), "truth": "none"})
    neg += 1
for nm, det in (("ui_icon_guide", "ui_icon_guide"), ("ui_icon_planet_void", "ui_icon_planet_void")):
    spec = {"name": nm, "kind": "detector", "detector": det, "threshold": 0.5,
            "note": "UI 字形图标（委托 ui_icons.find_icon；形状掩码、不吃底色）"}
    io.open(os.path.join(set_dir, nm + ".set.json"), "w", encoding="utf-8").write(json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
print("samples", len(samples), "pos", sum(1 for x in samples if x["truth"] != "none"), "neg", neg)
