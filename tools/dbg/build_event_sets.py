# -*- coding: utf-8 -*-
"""从 `assets/du` 的事件语料生成识别集（41 类）与评测样本。

- 类 = `assets/du/events/clean/index.json` 的 41 个 id（ev_0001..ev_0041），模板 = `events/clean/<id>.png`；
- 正样本 = `events_all` + `events_b/c/d` 里能映射到某个 id 的图：
  · 与 clean 图**字节相同**（sha 同）⇒ 该 id；
  · 文件名带前缀 `events_x__<名>` / `events_v7__<名>` / 裸名 ⇒ 用 clean index 的 aliases 反查 id；
- 负样本 = `assets/du/negatives/{crops,frames}` + 4 张实机非事件帧（truth="none"）。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
A = REPO / "assets" / "du"
CLEAN = A / "events" / "clean"
OUT = REPO / "tests" / "data" / "sets" / "events"

SCALES = [1.0]
#: 阈值：正样本（41 类里自己）≥0.999、异类最高 0.937 ⇒ 0.96 落在中间偏上（p95 异类 0.934）
THRESHOLD = 0.96


def _norm(s: str) -> str:
    return re.sub(r"[\s_（）()·.．,，!！?？\-—–~～'\"“”‘’]", "", s)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]


def main():
    idx = json.loads((CLEAN / "index.json").read_text(encoding="utf-8"))
    items = idx["items"]
    clean_hash = {_sha(CLEAN / (it["id"] + ".png")): it["id"] for it in items}
    alias2id = {_norm(a): it["id"] for it in items for a in it.get("aliases", [])}

    def resolve(fname: str, p: Path) -> str | None:
        h = _sha(p)
        if h in clean_hash:
            return clean_hash[h]
        base = p.stem
        if "__" in base:
            pref, rest = base.split("__", 1)
            key = _norm(pref.replace("_", "") + rest)
        else:
            key = _norm(base)
        for cand in (key, "eventsv7" + key, "events" + key):
            if cand in alias2id:
                return alias2id[cand]
        for it in items:
            if _norm(it["name"]) == key:
                return it["id"]
        return None

    samples = []
    pos_by_id = {it["id"]: [] for it in items}
    unmapped = []
    for d in ("events_all", "events_b", "events_c", "events_d"):
        for p in sorted((A / d).glob("*.png")):
            tid = resolve(p.name, p)
            if not tid:
                unmapped.append(str(p.relative_to(REPO)).replace("\\", "/"))
                continue
            rel = str(p.relative_to(REPO)).replace("\\", "/")
            samples.append({"file": rel, "truth": tid})
            pos_by_id[tid].append(rel)

    # 负样本（truth="none"）
    neg = []
    for d in ("negatives/crops", "negatives/frames"):
        for p in sorted((A / d).glob("*")):
            if p.suffix.lower() in (".png", ".jpg"):
                neg.append({"file": str(p.relative_to(REPO)).replace("\\", "/"), "truth": "none"})
    for rel in ("tests/data/station_select_zhuanhua.jpg", "tests/data/choice_single_card_4k.jpg",
                "tests/data/door_open_near_4k.jpg", "tests/data/door_none_battle_4k.jpg"):
        if (REPO / rel).exists():
            neg.append({"file": rel, "truth": "none"})
    samples.extend(neg)

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.set.json"):
        old.unlink()
    for it in items:
        eid = it["id"]
        spec = {
            "name": eid,
            "kind": "template",
            "description": "事件画：%s（别名 %d 条：%s…）" % (
                it.get("name", ""), len(it.get("aliases", [])),
                ", ".join(it.get("aliases", [])[:3])),
            "templates": ["assets/du/events/clean/%s.png" % eid],
            "scales": SCALES,
            "threshold": THRESHOLD,
            "positives": pos_by_id[eid][:6],
            "negatives": ["assets/du/negatives/crops", "assets/du/negatives/frames"],
        }
        (OUT / ("%s.set.json" % eid)).write_text(
            json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "samples.json").write_text(
        json.dumps({"samples": samples, "unmapped": unmapped}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print("sets %d | samples %d（含 none %d）| unmapped %d" % (
        len(list(OUT.glob("*.set.json"))), len(samples), len(neg), len(unmapped)))


if __name__ == "__main__":
    main()
