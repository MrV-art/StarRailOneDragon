import io, json, os, sys
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import ui_flow as UF

scan = json.load(open(R + r"\debug\mask_scan.json", encoding="utf-8"))
crop_dir = os.path.join(R, "tests", "data", "mask_names"); os.makedirs(crop_dir, exist_ok=True)
set_dir = os.path.join(R, "tests", "data", "sets", "mask_name"); os.makedirs(set_dir, exist_ok=True)

NAMES = ["敷衍面具", "斗士面具", "操盘面具"]
samples = []
for r in scan:
    p = os.path.join(R, "debug", "frames", r["day"], r["frame"] + ".jpg")
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None: continue
    x, y, w, h = UF.MASK_LIST_BOX
    H, W = img.shape[:2]
    crop = img[int(y*H):int((y+h)*H), int(x*W):int((x+w)*W)]
    cf = os.path.join(crop_dir, r["frame"] + "_box.png")
    cv2.imencode(".png", crop)[1].tofile(cf)
    for (t, rx, ry) in r["rows_in_box"]:
        truth = t if t in NAMES else "none"
        samples.append({"file": "tests/data/mask_names/" + os.path.basename(cf), "truth": truth,
                        "ocr_texts": [t], "source": "mask 帧 %s 列表区 OCR 行（人眼 sheet debug/shots/mask_name_sheet.jpg）" % r["frame"]})
for i, nm in enumerate(NAMES):
    spec = {"name": "mask:" + nm, "label": nm, "kind": "text", "patterns": [nm],
            "priority": i, "region": list(UF.MASK_LIST_BOX),
            "note": "面具列表区「…面具」名字（生产 `ui_flow.mask_candidates`：以面具结尾 len>2 + MASK_LIST_BOX）",
            "source": "2026-12-19 实机帧 12 张 + 日志 mask 候选 + 人眼 sheet"}
    io.open(os.path.join(set_dir, "mask_%d.set.json" % i), "w", encoding="utf-8").write(
        json.dumps(spec, ensure_ascii=False, indent=1) + "\n")
io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(
    json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
from collections import Counter
print("samples", len(samples), dict(Counter(s["truth"] for s in samples)))
