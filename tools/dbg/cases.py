# -*- coding: utf-8 -*-
"""识别素材语料库维护工具（**通用**：OCR / 图像 / 几何都走这里）。

规约见 `docs/识别素材规约.md`。数据在 `tests/data/cases/<domain>.jsonl`。

用法：
    python tools/dbg/cases.py add --domain ocr --kind stage --raw "..." --cur 7 --total 13 --station 战斗
    python tools/dbg/cases.py add --domain vision --kind found_at --raw planet_void --frame tests/data/guide_page_4k.jpg --x 1153 --y 407 --min-score 0.9
    python tools/dbg/cases.py harvest --domain ocr
    python tools/dbg/cases.py stats
"""
from __future__ import annotations

import argparse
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

REPO = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
CASES_DIR = os.path.join(REPO, "tests", "data", "cases")
SHOTS = r"D:\_GAME_miHoYoAutomation\debug_shots"

STAGE_RE = re.compile(r"[（(]?\s*(\d{1,2})\s*[/／]\s*(\d{1,2})\s*[)）]?\s*第.位面")


def path_of(domain: str) -> str:
    return os.path.join(CASES_DIR, f"{domain}.jsonl")


def load(domain: str | None = None) -> list[dict]:
    if domain:
        paths = [path_of(domain)]
    else:
        paths = sorted(glob.glob(os.path.join(CASES_DIR, "*.jsonl")))
    rows: list[dict] = []
    for p in paths:
        if not os.path.isfile(p):
            continue
        for line in io.open(p, encoding="utf-8"):
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def save(domain: str, rows: list[dict]) -> None:
    os.makedirs(CASES_DIR, exist_ok=True)
    with io.open(path_of(domain), "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _key(row: dict) -> tuple:
    return (row.get("domain"), row.get("kind"), row.get("raw"))


def _stage_fragment(joined: str) -> str | None:
    fields = (joined or "").split("|")
    for i, f in enumerate(fields):
        if not STAGE_RE.search(f):
            continue
        frag = f.strip()
        if "位面" not in frag and i + 1 < len(fields):
            frag += fields[i + 1].strip()
        return frag[:40]
    return None


def _stage_expect(frag: str) -> dict | None:
    m = STAGE_RE.search(frag or "")
    if not m:
        return None
    cur, total = int(m.group(1)), int(m.group(2))
    if not (1 <= cur <= total <= 20):
        return None
    return {"cur": str(cur), "total": str(total)}


def harvest_ocr(rows: list[dict], seen: set) -> tuple[int, int]:
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    added = skipped = 0

    def push(kind: str, raw: str, source: str, note: str, expect) -> None:
        nonlocal added
        if not raw or len(raw) < 4:
            return
        row = {"domain": "ocr", "kind": kind, "raw": raw, "expect": expect,
               "source": source, "note": note, "origin": "harvested", "locked": True}
        k = _key(row)
        if k in seen:
            return
        rows.append(row)
        seen.add(k)
        added += 1

    def push_state(texts: str, source: str, note: str, recorded: str) -> None:
        """state 行要求「录像判定」与「当前判定」一致才收录（两源互证）。"""
        nonlocal skipped
        if not texts or len(texts) < 4 or not recorded or recorded == "unknown":
            return
        if F.classify(texts) != recorded:
            skipped += 1
            return
        push("state", texts[:400], source, note, recorded)

    # ① 手动单步录制
    for p in sorted(glob.glob(os.path.join(SHOTS, "path_record", "*", "path.jsonl"))):
        sess = os.path.basename(os.path.dirname(p))
        for line in io.open(p, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            texts = rec.get("texts")
            state = rec.get("state") or ""
            if isinstance(texts, list):
                texts = "|".join(str(t) for t in texts)
            src = f"path_record/{sess} {rec.get('ts', '')}"
            push_state(texts or "", src, f"手动单步·{state}", state)
            frag = _stage_fragment(texts or "")
            if frag:
                push("stage", frag, src, "手动单步·阶段行", _stage_expect(frag))

    # ② 自动归档
    idx = os.path.join(SHOTS, "state_samples", "index.jsonl")
    if os.path.isfile(idx):
        for line in io.open(idx, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            texts = rec.get("texts") or ""
            if isinstance(texts, list):
                texts = "|".join(str(t) for t in texts)
            push_state(texts, f"state_samples {rec.get('ts', '')}",
                       f"自动归档·{rec.get('state')}", rec.get("state") or "")

    # ③ 全流程逐帧（只锁阶段行数字）
    gp = os.path.join(SHOTS, "divuni_guided", "screens.jsonl")
    if os.path.isfile(gp):
        for line in io.open(gp, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            texts = rec.get("texts") or []
            if isinstance(texts, str):
                texts = [texts]
            frag = _stage_fragment("|".join(str(t) for t in texts))
            if frag:
                push("stage", frag, f"divuni_guided {rec.get('ts', '')}", "全流程逐帧·阶段行",
                     _stage_expect(frag))
    return added, skipped


def cmd_add(a) -> int:
    rows = load(a.domain)
    row = {"domain": a.domain, "kind": a.kind, "raw": a.raw,
           "source": a.source or "manual", "note": a.note or "", "origin": "manual"}
    if a.domain == "ocr":
        if a.kind == "stage":
            row["expect"] = (None if a.cur is None
                             else {"cur": str(a.cur), "total": str(a.total),
                                   "station": a.station or ""})
        elif a.kind == "state":
            row["expect"] = a.state
        else:
            row["expect"] = {"key": a.key}
    elif a.domain == "vision":
        if a.kind == "found_at":
            row["expect"] = {"name": a.raw, "frame": a.frame, "x": a.x, "y": a.y,
                             "tol": a.tol, "min_score": a.min_score}
        else:
            row["expect"] = {"name": a.raw, "frame": a.frame}
    else:
        row["expect"] = a.expect or {}
    if _key(row) in {_key(r) for r in rows}:
        print("已存在，跳过")
        return 0
    rows.append(row)
    save(a.domain, rows)
    print(f"已追加 {a.domain}/{a.kind}（该域共 {len(rows)} 条）")
    return 0


def stats() -> int:
    from collections import Counter
    rows = load()
    print("总条数:", len(rows))
    print("按域:", dict(Counter(r["domain"] for r in rows)))
    print("按域/kind:", dict(Counter(f"{r['domain']}/{r['kind']}" for r in rows)))
    print("按来源:", dict(Counter(r.get("origin", "manual") for r in rows)))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="识别素材语料库（通用）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("harvest", help="自动采集（目前支持 ocr）")
    h.add_argument("--domain", default="ocr", choices=["ocr"])

    a = sub.add_parser("add", help="手工追加一条")
    a.add_argument("--domain", required=True, choices=["ocr", "vision", "geometry"])
    a.add_argument("--kind", required=True)
    a.add_argument("--raw", required=True)
    a.add_argument("--cur")
    a.add_argument("--total")
    a.add_argument("--station", default="")
    a.add_argument("--state")
    a.add_argument("--key")
    a.add_argument("--frame")
    a.add_argument("--x", type=int)
    a.add_argument("--y", type=int)
    a.add_argument("--tol", type=int, default=25)
    a.add_argument("--min-score", dest="min_score", type=float, default=0.85)
    a.add_argument("--expect")
    a.add_argument("--source")
    a.add_argument("--note")

    sub.add_parser("stats", help="统计")
    args = ap.parse_args()

    if args.cmd == "harvest":
        rows = load("ocr")
        added, skipped = harvest_ocr(rows, {_key(r) for r in rows})
        save("ocr", rows)
        print(f"新增 {added} 条" + (f"，跳过 {skipped} 条（两源不一致）" if skipped else ""))
        return stats()
    if args.cmd == "add":
        return cmd_add(args)
    return stats()


if __name__ == "__main__":
    raise SystemExit(main())
