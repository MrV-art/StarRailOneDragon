# -*- coding: utf-8 -*-
"""建「事件标题牌」识别集（第十二组）：debug/event_title_scan.json → tests/data/sets/event_title/。

真值：日志「标题牌=N」的 N（= 生产 `_find_event_titles` 当时的结果）——
人眼过 contact sheet `debug/shots/event_title_sheet_pos.jpg` / `_neg.jpg` 确认：
正样本顶部能看到浮空标题（「冥界航行」「一抹色彩」…），负样本看不到。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    scan = json.load(io.open(os.path.join(REPO, "debug", "event_title_scan.json"),
                             encoding="utf-8"))
    out_dir = os.path.join(REPO, "tests", "data", "event_title", "frames")
    os.makedirs(out_dir, exist_ok=True)
    set_dir = os.path.join(REPO, "tests", "data", "sets", "event_title")
    os.makedirs(set_dir, exist_ok=True)

    samples = []
    for i, r in enumerate(scan.get("pos", [])):
        dst = os.path.join(out_dir, "pos_%02d_%s.jpg" % (i, r["frame"]))
        shutil.copyfile(r["path"], dst)
        samples.append({"file": "tests/data/event_title/frames/" + os.path.basename(dst),
                        "truth": "event_title", "src": r["frame"], "n_titles": r["n_titles"]})
    for i, r in enumerate(scan.get("neg", [])):
        dst = os.path.join(out_dir, "neg_%02d_%s.jpg" % (i, r["frame"]))
        shutil.copyfile(r["path"], dst)
        samples.append({"file": "tests/data/event_title/frames/" + os.path.basename(dst),
                        "truth": "none", "src": r["frame"], "n_titles": r["n_titles"]})

    spec = {
        "name": "event_title",
        "kind": "detector",
        "detector": "event_title",
        "threshold": 0.5,
        "note": "事件标题牌（生产 `_find_event_titles`：顶部 497px 带、黑底白字 经 event_mask 扣 UI）",
    }
    io.open(os.path.join(set_dir, "event_title.set.json"), "w", encoding="utf-8").write(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
    io.open(os.path.join(set_dir, "samples.json"), "w", encoding="utf-8").write(
        json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
    print("sets written: 1 | samples: %d (pos %d / neg %d)" % (
        len(samples), sum(1 for s in samples if s["truth"] == "event_title"),
        sum(1 for s in samples if s["truth"] == "none")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
