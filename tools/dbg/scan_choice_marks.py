import io, json, os, re, sys
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src")); os.chdir(R)
import cv2, numpy as np
from sr_od.app.div_uni.m7a_port import choice as CH

def load(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)

d = json.load(open(R + r"\tests\data\sets\choice_title\samples.json", encoding="utf-8"))
smp = d["samples"] if isinstance(d, dict) else d
frames = set()
for x in smp:
    m = re.search(r"帧 (\d{8})/(\d+_\d+)\.jpg", x.get("source", ""))
    if m:
        frames.add((m.group(1), m.group(2)))
frames = sorted(frames)
rows = []
for day, fn in frames:
    p = os.path.join(R, "debug", "frames", day, fn + ".jpg")
    img = load(p)
    if img is None: continue
    rects = CH.card_rects(img)
    pres = CH.present_slots(img)
    for i in pres:
        x1, y1, x2, y2 = rects[i]
        card = img[y1:y2, x1:x2]
        tier, sc, why = CH.mark_tier(img, rects[i])
        g = CH.green_ratio(img, rects[i])
        rows.append({"day": day, "frame": fn, "slot": i, "tier": tier, "why": why,
                     "green": round(float(g), 3), "card": card})
from collections import Counter
print("cards", len(rows), "badge", sum(1 for r in rows if r["tier"] >= 1), "green", sum(1 for r in rows if r["green"] >= CH.GREEN_MIN_RATIO))
# sheets：把 card 右上角（MARK_ROI 区域）放大 + 整卡缩略
def sheet(items, out, cols=6):
    tiles = []
    for r in items:
        c = r["card"]; h, w = c.shape[:2]
        x1 = int(0.83*w); y1 = 0; x2 = w; y2 = int(0.12*h)
        corner = c[y1:y2, x1:x2]
        sw = 320
        sh = int(corner.shape[0] * sw / max(1, corner.shape[1]))
        corner = cv2.resize(corner, (sw, max(30, sh)))
        th = int(c.shape[0] * 240 / c.shape[1])
        thumb = cv2.resize(c, (240, th))
        tile = np.zeros((max(thumb.shape[0], corner.shape[0]) + 22, 320, 3), np.uint8)
        tile[:thumb.shape[0], :240] = thumb
        tile[:corner.shape[0], :corner.shape[1]] = corner if corner.shape[1] == 320 else tile[:corner.shape[0], :corner.shape[1]]
        cv2.putText(tile, "%s s%d t%d g%.2f" % (r["frame"], r["slot"], r["tier"], r["green"]), (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
        tiles.append(tile)
    if not tiles: return
    H, W = max(t.shape[0] for t in tiles), 320
    cols = min(cols, len(tiles)); rowsn = (len(tiles) + cols - 1)//cols
    sh2 = np.zeros((rowsn*H, cols*W, 3), np.uint8)
    for i, t in enumerate(tiles):
        rr, cc = divmod(i, cols); sh2[rr*H:rr*H+t.shape[0], cc*W:cc*W+t.shape[1]] = t
    cv2.imwrite(out, sh2); print("sheet", out, sh2.shape)

os.makedirs(R + r"\debug\shots", exist_ok=True)
sheet([r for r in rows if r["tier"] >= 1], R + r"\debug\shots\choice_mark_badge_sheet.jpg")
sheet([r for r in rows if r["green"] >= CH.GREEN_MIN_RATIO], R + r"\debug\shots\choice_mark_green_sheet.jpg")
sel = [r for r in rows if r["green"] < CH.GREEN_MIN_RATIO and r["tier"] < 1]
sheet(sel[:24], R + r"\debug\shots\choice_mark_none_sheet.jpg")
json.dump([{k: v for k, v in r.items() if k != "card"} for r in rows], open(R + r"\debug\choice_mark_scan.json", "w", encoding="utf-8"), ensure_ascii=False)
print("saved scan")
