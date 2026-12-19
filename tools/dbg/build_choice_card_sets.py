# -*- coding: utf-8 -*-
"""建「选择页卡面文字」识别集（第八组）：命途（choice_path）+ 卡名（choice_name）。

数据源：`debug/choice_card_scan.json`（diag_card1_* 选择页诊断帧，采样 1/3 → 40 帧的 OCR 行）。
真值 = 画面上的文字（OCR 自身，无独立真值）；本组量的是「同一张卡的读法一致性 / 噪声行会不会误命中」。
"""
import io
import json
import os
import sys

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
sys.path.insert(0, os.path.join(R, "src"))
os.chdir(R)

SCAN = os.path.join(R, "debug", "choice_card_scan.json")
PATHS = ["欢愉", "记忆", "巡猎", "毁灭", "繁育", "虚无", "智识", "同谐", "存护", "丰饶"]
OUT = os.path.join(R, "tests", "data", "sets")


def slug(name, i):
    return "%s_%02d" % (name, i)


d = json.load(io.open(SCAN, encoding="utf-8"))
files = d["files"]
print("frames:", len(files))

# ---------- choice_path ----------
path_specs = {}
for i, name in enumerate(PATHS):
    path_specs[name] = {"label": name, "kind": "text", "patterns": [name],
                        "priority": i, "region": "卡面下方命途带 (y 0.70~0.80)"}
path_samples = []
for rec in files:
    for t, x, y in rec["rows"]:
        if not (0.70 <= y <= 0.80 and 0.10 <= x <= 0.90):
            continue
        s = (t or "").strip()
        core = s.strip("「」[]【】 ")
        if core in PATHS:
            path_samples.append({"file": rec["file"], "truth": core, "ocr_texts": [s],
                                 "source": "diag_card1 命途带"})
        elif "·" in s and all(p in s for p in s.split("·")):
            continue   # 方程命途组合（虚无·智识）——不是单个命途，不入样本
        elif len(s) >= 6:
            path_samples.append({"file": rec["file"], "truth": "none", "ocr_texts": [s],
                                 "source": "diag_card1 命途带（描述折行溢出）"})
print("path samples:", len(path_samples))

# ---------- choice_name ----------
from collections import Counter as _C
names = _C()
for rec in files:
    for t, x, y in rec["rows"]:
        if 0.44 <= y <= 0.535 and 0.15 <= x <= 0.85:
            names[(t or "").strip()] += 1
# 同一张卡的两种写法（OCR 噪声）：官方（米游社）是「枯坟野冢俏佳人」，OCR 也读出过「枯坟野家俏佳人」
VARIANTS = {"枯坟野家俏佳人": "枯坟野冢俏佳人"}
name_list = [n for n in names if len(n) >= 2 and n not in VARIANTS]
name_list.sort(key=lambda n: (-names[n], n))
name_specs = {}
for i, n in enumerate(name_list):
    pats = [n] + [v for v, c in VARIANTS.items() if c == n]
    name_specs[n] = {"label": n, "kind": "text", "patterns": pats,
                     "priority": i, "region": "卡名带 (y 0.44~0.535)"}
name_samples = []
for rec in files:
    for t, x, y in rec["rows"]:
        if not (0.44 <= y <= 0.535 and 0.15 <= x <= 0.85):
            continue
        s = (t or "").strip()
        if len(s) >= 2:
            name_samples.append({"file": rec["file"], "truth": VARIANTS.get(s, s), "ocr_texts": [s],
                                 "source": "diag_card1 卡名带"})
        else:
            name_samples.append({"file": rec["file"], "truth": "none", "ocr_texts": [s],
                                 "source": "diag_card1 卡名带（噪声）"})
print("name classes:", len(name_list), "samples:", len(name_samples))


def write_group(dirname, specs, samples, order):
    d = os.path.join(OUT, dirname)
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if f.endswith(".set.json"):
            os.remove(os.path.join(d, f))
    for i, name in enumerate(order):
        fn = os.path.join(d, "card_%02d.set.json" % i)
        io.open(fn, "w", encoding="utf-8").write(json.dumps(specs[name], ensure_ascii=False, indent=1))
    io.open(os.path.join(d, "samples.json"), "w", encoding="utf-8").write(
        json.dumps(samples, ensure_ascii=False, indent=1))
    print(dirname, "sets", len(order), "samples", len(samples))


write_group("choice_path", path_specs, path_samples, PATHS)
write_group("choice_name", name_specs, name_samples, name_list)

# ---------- confusion 自测 ----------
from sr_od.app.div_uni.m7a_port import recog_text as T


def report(dirname):
    d = os.path.join(OUT, dirname)
    specs = T.load_sets(d)
    samples = T.load_samples(os.path.join(d, "samples.json"))
    rep = T.confusion(specs, samples)
    bad = [r for r in rep["rows"] if r["truth"] != (r["pred"] or "none")]
    print(dirname, "correct", rep.get("correct"), "/", rep.get("total"), "bad", len(bad))
    for r in bad[:12]:
        print("   BAD", r)
    return rep


report("choice_path")
report("choice_name")
