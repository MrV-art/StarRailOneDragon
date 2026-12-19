import io, json, sys, os, shutil
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import event_select as ES
out_dir = os.path.join(R, "tests", "data", "event_pill", "frames"); os.makedirs(out_dir, exist_ok=True)
set_dir = os.path.join(R, "tests", "data", "sets", "event_pill"); os.makedirs(set_dir, exist_ok=True)
res = json.load(open(R + r"\debug\event_pill_neg_scan.json", encoding="utf-8"))
samples = []
for r in res:
    src = os.path.join(R, "debug", "frames", r["day"], r["frame"] + ".jpg")
    if not os.path.isfile(src): continue
    tag = "pos" if r["pill"] else "neg"
    dst = os.path.join(out_dir, "%s_%s.jpg" % (tag, r["frame"]))
    shutil.copyfile(src, dst)
    samples.append({"file": "tests/data/event_pill/frames/" + os.path.basename(dst),
                    "truth": "event_pill" if r["pill"] else "none", "src": r["frame"]})
for nm, truth in (("event_option_selected.png", "event_pill"), ("event_option_page_none.png", "none")):
    dst = os.path.join(out_dir, ("pos_" if truth != "none" else "neg_") + nm)
    shutil.copyfile(os.path.join(R, "tests", "data", nm), dst)
    samples.append({"file": "tests/data/event_pill/frames/" + os.path.basename(dst), "truth": truth, "src": nm})
for nm, truth in (("_after_option.png", "event_pill"), ("_panel_options.png", "none"), ("_midfar_options.png", "none")):
    p = os.path.join(R, "debug", "shots", nm)
    if not os.path.isfile(p): continue
    dst = os.path.join(out_dir, ("pos_" if truth != "none" else "neg_") + nm)
    shutil.copyfile(p, dst)
    samples.append({"file": "tests/data/event_pill/frames/" + os.path.basename(dst), "truth": truth, "src": nm})
spec = {"name": "event_pill", "kind": "detector", "detector": "event_pill", "threshold": 0.5,
        "note": "事件选项页的白色「确定」药丸（委托 event_select.find_confirm_pill；未选选项时没有药丸）"}
io.open(os.path.join(set_dir, "event_pill.set.json"), "w", encoding="utf-8").write(json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
print("samples", len(samples), "pos", sum(1 for s in samples if s["truth"] == "event_pill"), "neg", sum(1 for s in samples if s["truth"] == "none"))
