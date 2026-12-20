#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""识别集（set）**全部组的汇总报告** —— 一条命令跑完所有对象，打印一张总表。

用法::

    python tools/dbg/recog_report.py                 # 全部组
    python tools/dbg/recog_report.py --only door,station
    python tools/dbg/recog_report.py --out debug/recog_report.json

每组 = 一组 set（同一个要认的对象）+ 一份 samples.json（人标真值）。跑完打印：
组名 / set 数 / 样本数 / 对几个 / 最差 margin / 误判清单。退出码 0 = 全部组全对，1 = 有误判。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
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

#: (组名, set 的 glob（相对仓库根）, samples.json)
GROUPS = [
    ("door", "tests/data/sets/door_*.set.json", "tests/data/sets/samples.json"),
    ("station", "tests/data/sets/station/*.set.json", "tests/data/sets/station/samples.json"),
    ("event_corpus", "tests/data/sets/events/*.set.json", "tests/data/sets/events/samples.json"),
    ("event_blue_frame", "tests/data/sets/event_blue_frame.set.json", "tests/data/sets/event_samples.json"),
    ("event_frame", "tests/data/sets/event_frame_generic.set.json",
     "tests/data/sets/event_frame_samples.json"),
    ("prompt_text", "tests/data/sets/prompt_text/*.set.json",
     "tests/data/sets/prompt_text/samples.json"),
    ("choice_title", "tests/data/sets/choice_title/*.set.json",
     "tests/data/sets/choice_title/samples.json"),
    ("station_name", "tests/data/sets/station_name/*.set.json",
     "tests/data/sets/station_name/samples.json"),
    ("event_title", "tests/data/sets/event_title/*.set.json",
     "tests/data/sets/event_title/samples.json"),
    ("choice_mark", "tests/data/sets/choice_mark/*.set.json",
     "tests/data/sets/choice_mark/samples.json"),
    ("event_pill", "tests/data/sets/event_pill/*.set.json",
     "tests/data/sets/event_pill/samples.json"),
    ("enemy_plate", "tests/data/sets/enemy_plate/*.set.json",
     "tests/data/sets/enemy_plate/samples.json"),
    ("weekly_claim", "tests/data/sets/weekly_claim/*.set.json",
     "tests/data/sets/weekly_claim/samples.json"),
    ("battle_state", "tests/data/sets/battle_state/*.set.json",
     "tests/data/sets/battle_state/samples.json"),
    ("choice_path", "tests/data/sets/choice_path/*.set.json",
     "tests/data/sets/choice_path/samples.json"),
    ("choice_name", "tests/data/sets/choice_name/*.set.json",
     "tests/data/sets/choice_name/samples.json"),
    ("mask_name", "tests/data/sets/mask_name/*.set.json",
     "tests/data/sets/mask_name/samples.json"),
    ("badge_book", "tests/data/sets/badge_book/*.set.json",
     "tests/data/sets/badge_book/samples.json"),
    ("speed_toggle", "tests/data/sets/speed_toggle/*.set.json",
     "tests/data/sets/speed_toggle/samples.json"),
    ("auto_battle", "tests/data/sets/auto_battle/*.set.json",
     "tests/data/sets/auto_battle/samples.json"),
    ("ui_icon", "tests/data/sets/ui_icon/ui_icon_*.set.json",
     "tests/data/sets/ui_icon/samples.json"),
    ("weekly_panel", "tests/data/sets/weekly_text/weekly_panel.set.json",
     "tests/data/sets/weekly_text/samples_panel.json"),
    ("weekly_claim_btn", "tests/data/sets/weekly_text/weekly_claim_btn.set.json",
     "tests/data/sets/weekly_text/samples_btn.json"),
    ("weekly_claim_popup", "tests/data/sets/weekly_text/weekly_claim_popup.set.json",
     "tests/data/sets/weekly_text/samples_popup.json"),
]


def load_group(sets_glob: str):
    """按 glob 只加载这一组的 set（`load_sets` 是按目录的，这里要按文件过滤）。

    返回 (kind, specs)：图像类是 `{name: spec}`；**文字类（kind=text）是 list**（recog_text 的约定）。
    """
    items = []
    for f in sorted(glob.glob(str(_REPO / sets_glob))):
        spec = json.loads(Path(f).read_text(encoding="utf-8"))
        spec.setdefault("threshold", 0.5)
        spec["_path"] = f
        items.append(spec)
    if items and all(s.get("kind") == "text" for s in items):
        return "text", items
    return "image", {s["name"]: s for s in items}


def load_samples_any(path: str):
    d = json.loads((Path(path) if os.path.isabs(path) else _REPO / path).read_text(encoding="utf-8"))
    return d["samples"] if isinstance(d, dict) else d

def _worst(rep: dict, n: int = 3) -> list:
    rows = rep.get("samples") or rep.get("rows") or []
    out = []
    for r in rows:
        if isinstance(r, dict) and r.get("margin") is not None:
            out.append((float(r["margin"]), r.get("file"), r.get("truth"), r.get("pred")))
    out.sort()
    return out[:n]


def run_group(name: str, sets_glob: str, samples_path: str) -> dict:
    kind, specs = load_group(sets_glob)
    if not specs:
        return {"name": name, "skipped": "no sets", "total": 0, "correct": 0}
    try:
        samples = load_samples_any(samples_path)
    except Exception as exc:  # noqa: BLE001
        return {"name": name, "skipped": "no samples: %s" % exc, "total": 0, "correct": 0}
    nset = len(specs) if isinstance(specs, list) else len(specs)
    if kind == "text":
        from sr_od.app.div_uni.m7a_port import recog_text as RT
        rep = RT.confusion(specs, samples)
    else:
        rep = RS.confusion(specs, samples)
    bad = [r for r in (rep.get("rows") or [])
           if isinstance(r, dict) and r.get("truth") != r.get("pred")]
    return {
        "name": name,
        "kind": kind,
        "sets": nset,
        "total": int(rep.get("total", len(samples))),
        "correct": int(rep.get("correct", 0)),
        "bad": bad[:5],
        "worst": _worst(rep),
    }

def main() -> int:
    ap = argparse.ArgumentParser(description="识别集 全部组汇总报告")
    ap.add_argument("--only", default="", help="只跑这些组（逗号分隔）")
    ap.add_argument("--out", default="debug/recog_report.json")
    a = ap.parse_args()
    only = {x.strip() for x in a.only.split(",") if x.strip()}

    results = []
    any_bad = False
    for name, sets_glob, samples in GROUPS:
        if only and name not in only:
            continue
        r = run_group(name, sets_glob, samples)
        results.append(r)
        if r.get("skipped"):
            print("%-16s SKIP  %s" % (name, r["skipped"]))
            continue
        ok = r["correct"] == r["total"]
        any_bad = any_bad or not ok
        print("%-16s %2d set  %3d 样本  %3d/%3d  %s  worst=%s"
              % (name, r["sets"], r["total"], r["correct"], r["total"],
                 "OK" if ok else "FAIL",
                 ("%.3f" % r["worst"][0][0]) if r["worst"] else "-"))
        for m, f, t, p in r["worst"][:2]:
            print("    margin %.3f  %s  truth=%s pred=%s" % (m, os.path.basename(str(f)), t, p))
        for b in r["bad"][:3]:
            print("    BAD %s truth=%s pred=%s" % (b.get("file"), b.get("truth"), b.get("pred")))

    out = a.out if os.path.isabs(a.out) else str(_REPO / a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    summary = [{k: v for k, v in r.items() if k != "report"} for r in results]
    Path(out).write_text(json.dumps({"groups": summary}, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    print("saved %s" % out)
    return 1 if any_bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
