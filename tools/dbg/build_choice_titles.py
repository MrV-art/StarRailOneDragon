# -*- coding: utf-8 -*-
"""建「选择页标题」文字识别集（第六组）：日志 选择页「X」→ 找帧 → 标题带 crop + OCR → samples.json / set json。

真值 = 页面身份：请选择方程/选择方程 同页归 选择方程；请选择奇物/选择奇物 同页归 选择奇物；
日志 选择页「愿力满盈」的帧（横幅）归 选择惊世奇迹。原始标签存在 truth_raw。
"""
import io
import os
import re
import glob
import json
import random
import sys

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)
import cv2
import numpy as np
from sr_od.app.div_uni.m7a_port import runner as R

BAND = (0.00, 0.03, 0.72, 0.17)   # x,y,w,h 归一化（覆盖左上标题与居中标题）
OUTDIR = os.path.join(REPO, "tests", "data", "choice_titles")
SETDIR = os.path.join(REPO, "tests", "data", "sets", "choice_title")
os.makedirs(OUTDIR, exist_ok=True)
os.makedirs(SETDIR, exist_ok=True)

# ---- 1) 日志里的 选择页「X」 事件 ----
ev = []
for lp in sorted(glob.glob(os.path.join(os.environ["TEMP"], "cont_run*.log"))):
    for line in io.open(lp, encoding="utf-8", errors="replace"):
        m = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}):(\d{2}).*选择页「([^」]+)」", line)
        if m:
            ev.append((m.group(1).replace("-", ""), m.group(2) + m.group(3) + m.group(4), m.group(5)))


def secs(h):
    return int(h[:2]) * 3600 + int(h[2:4]) * 60 + int(h[4:6])


def fsec(name):
    m = re.search(r"_(\d{6})\.jpg$", name)
    return secs(m.group(1)) if m else None


fr = {}
for d in glob.glob(os.path.join(REPO, "debug", "frames", "2026121*")):
    fr[os.path.basename(d)] = sorted(os.path.basename(f) for f in glob.glob(os.path.join(d, "*.jpg")))

seen = set()
picked = []
for day, hms, title in ev:
    cand = [(abs(fsec(f) - secs(hms)), f) for f in fr.get(day, []) if fsec(f) is not None]
    if not cand:
        continue
    cand.sort()
    if cand[0][0] <= 20:
        key = (day, cand[0][1])
        if key in seen:
            continue
        seen.add(key)
        picked.append((day, cand[0][1], title))

from collections import Counter as _C
_c = _C(t for _, _, t in picked)
print("title counts:", dict(_c))
random.seed(20261218)
rare = [(d, f, t) for (d, f, t) in picked if _c[t] <= 3]
common = [(d, f, t) for (d, f, t) in picked if _c[t] > 3]
if len(picked) > 80:
    random.shuffle(common)
    common = common[: max(0, 80 - len(rare))]
picked = rare + common
print("kept:", len(picked), "rare:", len(rare))
for i, (day, f, title) in enumerate(picked):
    pass
print("picked frames:", len(picked))

# ---- 2) 逐帧裁标题带 + OCR（带内行）→ 样本 ----
samples = []
slug_of = {}
for i, (day, f, title) in enumerate(picked):
    p = os.path.join(REPO, "debug", "frames", day, f)
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        continue
    h, w = img.shape[:2]
    x, y, bw, bh = BAND
    crop = img[int(y * h):int((y + bh) * h), int(x * w):int((x + bw) * w)]
    R._OBS["rows"] = None
    rows = R._ocr_frame_norm(img)
    x2 = x + bw
    y2 = y + bh
    texts = []
    for (t, rx, ry) in rows:
        if x <= rx <= x2 and y <= ry <= y2:
            texts.append(t)
    stem = "%s__%s" % (title, f.replace(".jpg", ""))
    cp = os.path.join(OUTDIR, stem + ".png")
    cv2.imencode(".png", crop)[1].tofile(cp)
    samples.append({"file": "tests/data/choice_titles/%s.png" % stem, "truth": title, "ocr_texts": texts,
                    "source": "日志 选择页「%s」+ 帧 %s/%s（标题带 0.00,0.03,0.72,0.17）" % (title, day, f)})
    slug_of.setdefault(title, len(slug_of))

# ---- 3) 负样本（none）：非选择页帧的同一带 ----
neg_src = []
for d in ("20261217", "20261218"):
    pass
cand_frames = sorted(glob.glob(os.path.join(REPO, "debug", "frames", "20261218", "*.jpg")))
random.shuffle(cand_frames)
neg_added = 0
for p in cand_frames:
    if neg_added >= 8:
        break
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        continue
    R._OBS["rows"] = None
    rows = R._ocr_frame_norm(img)
    h, w = img.shape[:2]
    x, y, bw, bh = BAND
    texts = [t for (t, rx, ry) in rows if x <= rx <= x + bw and y <= ry <= y + bh]
    blob = " ".join(texts)
    if any(t in blob for t in slug_of):
        continue
    crop = img[int(y * h):int((y + bh) * h), int(x * w):int((x + bw) * w)]
    stem = "none__" + os.path.basename(p).replace(".jpg", "")
    cv2.imencode(".png", crop)[1].tofile(os.path.join(OUTDIR, stem + ".png"))
    samples.append({"file": "tests/data/choice_titles/%s.png" % stem, "truth": "none", "ocr_texts": texts,
                    "source": "非选择页帧（标题带同样位置）"})
    neg_added += 1
print("samples:", len(samples), "neg:", neg_added)

with io.open(os.path.join(SETDIR, "samples.json"), "w", encoding="utf-8", newline="\n") as fh:
    json.dump(samples, fh, ensure_ascii=False, indent=1)

# ---- 4) 真值合并（页面身份）+ 5 类 set ----
MAP = {"请选择方程": "选择方程", "选择方程": "选择方程",
       "请选择奇物": "选择奇物", "选择奇物": "选择奇物",
       "愿力满盈": "选择惊世奇迹"}
for s in samples:
    s["truth_raw"] = s["truth"]
    s["truth"] = MAP.get(s["truth"], s["truth"])
with io.open(os.path.join(SETDIR, "samples.json"), "w", encoding="utf-8", newline="\n") as fh:
    json.dump(samples, fh, ensure_ascii=False, indent=1)

_classes = [
    ("选择祝福", ["选择祝福", "请选择祝福"]),
    ("选择你的奇迹", ["选择你的奇迹"]),
    ("选择惊世奇迹", ["选择惊世奇迹"]),
    ("选择方程", ["请选择方程", "选择方程"]),
    ("选择奇物", ["请选择奇物", "选择奇物"]),
]
for i, (label, pats) in enumerate(_classes):
    spec = {
        "name": "title:%s" % label, "label": label, "kind": "text", "patterns": pats,
        "priority": i + 1, "region": list(BAND),
        "note": "选择页标题（%s）；同页两种写法都收：%s" % (label, "/".join(pats)),
        "source": "2026-12-18 日志 选择页「X」+ 帧；真值=页面身份（愿力满盈帧归 选择惊世奇迹；请选择X 归 X）",
    }
    with io.open(os.path.join(SETDIR, "title_%02d.set.json" % i), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(spec, fh, ensure_ascii=False, indent=1)
print("sets:", [c[0] for c in _classes])
