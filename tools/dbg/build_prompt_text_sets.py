# -*- coding: utf-8 -*-
"""生成「文字类识别集」的素材（F 提示标签裁剪 + OCR 文本 + 人眼真值）。

用法：python tools/dbg/build_prompt_text_sets.py
- 框：PROMPT_BAND_CROP (0.52,0.45,0.30,0.32) → 360x384 PNG 存 tests/data/prompt_crops/
- 真值来自 contact sheet 的人眼核对（debug/prompt_crops/sheet.json）；
  「none」= 日志里 F 标签='' 的帧（裁出来 OCR 无字）。
- OCR 文本存进 tests/data/sets/prompt_text/samples.json（识别集的输入）。
"""
import glob
import io
import json
import os
import re
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

R = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(R, "src"))
os.chdir(R)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sr_od.app.div_uni.m7a_port import runner as R_  # noqa: E402

BAND = (0.52, 0.45, 0.30, 0.32)


def _band(frame_path):
    img = cv2.imdecode(np.fromfile(frame_path, dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    x, y, ww, hh = BAND
    crop = img[int(y * h):int((y + hh) * h), int(x * w):int((x + ww) * w)]
    return cv2.resize(crop, (360, 384))


def main():
    outdir = os.path.join(R, "tests", "data", "prompt_crops")
    os.makedirs(outdir, exist_ok=True)
    sheet = json.load(io.open(os.path.join(R, "debug", "prompt_crops", "sheet.json"), encoding="utf-8"))
    items = [(d["truth_visual"], d["frame"]) for d in sheet]
    pat = re.compile(r"F 标签=''.*?\[帧 (\d+_\d+\.jpg)\]")
    none_frames = set()
    for lg in glob.glob(os.path.join(os.environ.get("TEMP", ""), "cont_run*.log")):
        for line in io.open(lg, encoding="utf-8", errors="replace"):
            m = pat.search(line)
            if m:
                none_frames.add(m.group(1))
    none_frames = sorted(none_frames)[:5]
    index = {}
    for d in sorted(glob.glob(os.path.join(R, "debug", "frames", "*"))):
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(".jpg"):
                    index.setdefault(f, os.path.join(d, f))
    slug = {"阮·梅": "ruanmei"}
    samples = []
    for label, fr in items + [("none", f) for f in none_frames]:
        p = index.get(fr)
        if not p:
            continue
        crop = _band(p)
        name = ("none" if label == "none" else slug.get(label, label)) + "__" + fr.replace(".jpg", ".png")
        cv2.imencode(".png", crop)[1].tofile(os.path.join(outdir, name))
        rows = R_._ocr_frame_norm(crop)
        texts = [t.strip() for t, _x, _y in rows if t and t.strip()]
        samples.append({"file": "tests/data/prompt_crops/" + name, "truth": label, "ocr_texts": texts})
    json.dump(samples, io.open(os.path.join(R, "tests", "data", "sets", "prompt_text", "samples.json"),
                              "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("samples:", len(samples))


if __name__ == "__main__":
    main()
