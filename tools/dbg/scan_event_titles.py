# -*- coding: utf-8 -*-
"""扫描日志里的「标题牌=N」→ 配帧 → contact sheet（给事件标题牌识别集备料）。

用法：python tools/dbg/scan_event_titles.py
输出：debug/event_title_scan.json + debug/shots/event_title_sheet_pos.jpg / _neg.jpg
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "src"))

PAT_N = re.compile(r"标题牌=(\d+)")
PAT_FR = re.compile(r"\[帧 (\d+_\d+)\.jpg\]")
PAT_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2}) ")


def _frames_in_dir(day: str):
    d = os.path.join(REPO, "debug", "frames", day.replace("-", ""))
    if not os.path.isdir(d):
        return {}
    return {os.path.splitext(f)[0]: os.path.join(d, f) for f in os.listdir(d) if f.endswith(".jpg")}


def main() -> int:
    import cv2
    import numpy as np

    rows = []
    seen = set()
    for f in glob.glob(os.path.join(os.environ.get("TEMP", ""), "cont_run*.log")):
        for line in io.open(f, encoding="utf-8", errors="replace"):
            m = PAT_N.search(line)
            fr = PAT_FR.search(line)
            if not m or not fr:
                continue
            # 行格式：「2026-12-17 09:00:22,364 [INFO] ...」→ 日期在行首
            dm = PAT_DAY.match(line)
            if not dm:
                continue
            day = dm.group(1)
            key = (day, fr.group(1))
            if key in seen:
                continue
            seen.add(key)
            rows.append({"day": day, "frame": fr.group(1), "n_titles": int(m.group(1)),
                         "log": os.path.basename(f)})
    frames = {}
    for r in rows:
        if r["day"] not in frames:
            frames[r["day"]] = _frames_in_dir(r["day"])
        r["path"] = frames[r["day"]].get(r["frame"], "")
    print("标题牌 rows:", len(rows), "找到了帧的:", sum(1 for r in rows if r["path"]))

    # 裁顶部带（0~0.46）给 contact sheet 看
    def _tile(list_rows, out_path, cols=4):
        tiles = []
        for r in list_rows:
            img = cv2.imdecode(np.fromfile(r["path"], dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            h, w = img.shape[:2]
            top = img[0:int(0.46 * h), :]
            th = 180
            tw = int(top.shape[1] * th / top.shape[0])
            t = cv2.resize(top, (tw, th))
            cv2.putText(t, "%s n=%d" % (r["frame"], r["n_titles"]), (6, 22),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            tiles.append(t)
        if not tiles:
            return
        rows_n = (len(tiles) + cols - 1) // cols
        tw, th = tiles[0].shape[1], tiles[0].shape[0]
        sheet = np.zeros((rows_n * th, cols * tw, 3), dtype=np.uint8)
        for i, t in enumerate(tiles):
            rr, cc = divmod(i, cols)
            sheet[rr * th:(rr + 1) * th, cc * tw:(cc + 1) * tw] = t
        cv2.imencode(".jpg", sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 85])[1].tofile(out_path)
        print("sheet:", out_path, sheet.shape)

    pos = [r for r in rows if r["n_titles"] > 0 and r["path"]]
    neg = [r for r in rows if r["n_titles"] == 0 and r["path"]]
    # 负样本均匀抽 24 张
    step = max(1, len(neg) // 24)
    neg_s = neg[::step][:24]
    shots = os.path.join(REPO, "debug", "shots")
    os.makedirs(shots, exist_ok=True)
    _tile(pos[:48], os.path.join(shots, "event_title_sheet_pos.jpg"))
    _tile(neg_s, os.path.join(shots, "event_title_sheet_neg.jpg"))

    out = os.path.join(REPO, "debug", "event_title_scan.json")
    io.open(out, "w", encoding="utf-8").write(json.dumps(
        {"pos": pos, "neg": neg_s}, ensure_ascii=False, indent=1))
    print("saved", out, "pos", len(pos), "neg", len(neg_s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
