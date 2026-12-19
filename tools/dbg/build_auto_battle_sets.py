import io, sys, os, json, shutil
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import battle_ui as BU
def load(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
smp = json.load(open(R + r"\tests\data\sets\battle_state\samples.json", encoding="utf-8"))
smp = smp["samples"] if isinstance(smp, dict) else smp
out_dir = os.path.join(R, "tests", "data", "auto_battle", "frames"); os.makedirs(out_dir, exist_ok=True)
set_dir = os.path.join(R, "tests", "data", "sets", "auto_battle"); os.makedirs(set_dir, exist_ok=True)
samples = []
n_on = n_off = n_nb = 0
for x in smp:
    p = x["file"]
    if not os.path.isabs(p): p = os.path.join(R, p)
    if not os.path.isfile(p): print("missing", p); continue
    im = load(p)
    if im is None: continue
    st, sc = BU.auto_battle_state(im)
    if x.get("truth") == "battle":
        truth = "auto_battle_on" if st == "on" else "none"
        if st == "on": n_on += 1
        else: n_off += 1
        label = "on" if st == "on" else "off"
    else:
        if n_nb >= 4: continue
        truth = "none"; label = "none"; n_nb += 1
    dst = os.path.join(out_dir, "%s_%s.jpg" % (label, os.path.basename(p)))
    shutil.copyfile(p, dst)
    samples.append({"file": "tests/data/auto_battle/frames/" + os.path.basename(dst),
                    "truth": truth, "auto_state": st, "score": round(sc, 2), "src": os.path.basename(p)})
spec = {"name": "auto_battle_on", "kind": "detector", "detector": "auto_battle_on", "threshold": 0.5,
        "note": "自动战斗「金黄开启态」（生产 `battle_ui.auto_battle_state` == on）；off=白色图标 → unknown"}
io.open(os.path.join(set_dir, "auto_battle_on.set.json"), "w", encoding="utf-8").write(json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
from collections import Counter
print("samples", len(samples), dict(Counter(s['truth'] for s in samples)), "on", n_on, "off", n_off, "nb", n_nb)
