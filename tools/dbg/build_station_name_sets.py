#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""站点卡名字（文字）识别集 —— 第七组。

源数据：`scan_station_text.py` 生成的 `debug/station_text_scan.json`
（全部 station_select 帧、逐槽位：图标分类 = 独立真值；卡名带的 OCR 文本）。

规则：
- 样本：
  · 图标分类 != none 的槽位 → 真值 = 图标类的**中文名**（图像判据，和文字判据独立）；
  · 空槽（图标 none + 文本空）→ 真值 = none（防 pattern 假阳性）；抽样 ≤30。
- set：13 个站点名（`station_policy.ALL_STATIONS`），patterns=[名字]，priority=表内顺序。
- **暂不纳入**：转化 / 首领 / 休整（单卡页图标集未覆盖 → 没有独立真值）。

用法：python tools/dbg/build_station_name_sets.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))

from sr_od.app.div_uni.m7a_port import station_policy as SP  # noqa: E402

SCAN = _REPO / "debug" / "station_text_scan.json"
OUT_DIR = _REPO / "tests" / "data" / "sets" / "station_name"
STATION_SETS = _REPO / "tests" / "data" / "sets" / "station"
MAX_NONE = 30


def _cn_map() -> dict:
    out = {}
    for p in STATION_SETS.glob("*.set.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        out[d["name"]] = d.get("class_cn", "")
    return out


def main() -> int:
    if not SCAN.is_file():
        print("缺 %s（先跑 tools/dbg/scan_station_text.py）" % SCAN)
        return 2
    scan = json.loads(SCAN.read_text(encoding="utf-8"))
    cn = _cn_map()
    names = list(SP.ALL_STATIONS)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_DIR.glob("*.set.json"):
        old.unlink()
    for i, nm in enumerate(names):
        spec = {
            "name": "station_name:%s" % nm,
            "label": nm,
            "kind": "text",
            "patterns": [nm],
            "priority": i,
            "region": [0.18, 0.635, 0.64, 0.185],
            "note": "站点卡名字（卡名带 OCR 文本 → 站点名）",
            "source": "2026-12-19 scan_station_text（236 帧）；真值=站点卡图标分类（图像，独立）",
        }
        (OUT_DIR / ("station_name_%02d.set.json" % i)).write_text(
            json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")

    samples = []
    for o in scan:
        icon = o.get("icon")
        if icon and icon != "none":
            truth = cn.get(icon)
            if not truth:
                continue
            texts = [t for (t, _x, _y) in (o.get("text_rows") or [])]
            samples.append({
                "file": "debug/frames/%s/%s" % (o["day"], o["frame"]),
                "slot": o.get("slot"),
                "truth": truth,
                "ocr_texts": texts,
                "icon": icon,
                "icon_score": o.get("icon_score"),
            })
    # 空槽 none（抽样；每个 day 都取一点）
    none_rows = [o for o in scan if (o.get("icon") in (None, "none")) and not o.get("text_pred")]
    step = max(1, len(none_rows) // MAX_NONE)
    for o in none_rows[::step][:MAX_NONE]:
        samples.append({
            "file": "debug/frames/%s/%s" % (o["day"], o["frame"]),
            "slot": o.get("slot"),
            "truth": "none",
            "ocr_texts": [t for (t, _x, _y) in (o.get("text_rows") or [])],
        })

    (OUT_DIR / "samples.json").write_text(
        json.dumps(samples, ensure_ascii=False, indent=1), encoding="utf-8")
    cnt = Counter(s["truth"] for s in samples)
    print("sets %d  samples %d  none %d" % (len(names), len(samples), cnt["none"]))
    print("truth counts:", dict(cnt))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
