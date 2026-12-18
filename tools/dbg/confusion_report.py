#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""识别集（set）的**混淆矩阵**报告 —— 「两个 set 互喂，看能不能分清」。

用法::

    python tools/dbg/confusion_report.py
    python tools/dbg/confusion_report.py --sets tests/data/sets --samples tests/data/sets/samples.json
    python tools/dbg/confusion_report.py --out debug/confusion_door.json

读 ``tests/data/sets/*.set.json``（每个文件一个「要认的东西」）+ ``samples.json``（人标的真值），
对每个样本跑全部 set，打印「真值 × 预测」矩阵与每样本的分数/余量（margin），并落盘 JSON。

退出码：0 = 全对；2 = 有误判（同时会打印误判行）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))

from sr_od.app.div_uni.m7a_port import recog_sets as RS  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description="识别集混淆矩阵报告")
    ap.add_argument("--sets", default="tests/data/sets", help="set 目录（*.set.json）")
    ap.add_argument("--samples", default="tests/data/sets/samples.json", help="评测样本")
    ap.add_argument("--out", default="debug/confusion_door.json", help="落盘 JSON")
    a = ap.parse_args()

    specs = RS.load_sets(a.sets)
    samples = RS.load_samples(a.samples)
    rep = RS.confusion(specs, samples)
    print(RS.format_report(rep))

    out = Path(a.out)
    if not out.is_absolute():
        out = _REPO / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print("set 文件: %s" % ", ".join(str(Path(v["_path"]).name) for v in specs.values()))
    print("saved %s" % out)
    return 0 if rep["correct"] == rep["total"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
