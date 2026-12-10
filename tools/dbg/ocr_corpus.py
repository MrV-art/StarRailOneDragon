# -*- coding: utf-8 -*-
"""OCR 情形数据集维护工具：采集（正常+异常）/ 手工追加 / 统计。

数据文件：`tests/data/ocr_corpus.jsonl`（每行一条，UTF-8）

用法：
    python tools/dbg/ocr_corpus.py harvest [--limit 400]    # 从历史录制采集
    python tools/dbg/ocr_corpus.py add --kind stage --raw "..." --cur 7 --total 13 --station 战斗
    python tools/dbg/ocr_corpus.py stats

来源（都只读）：
    D:\\_GAME_miHoYoAutomation\\debug_shots\\path_record\\*\\path.jsonl   手动单步录制（带 state）
    D:\\_GAME_miHoYoAutomation\\debug_shots\\state_samples\\index.jsonl    自动归档（带 state）
    D:\\_GAME_miHoYoAutomation\\debug_shots\\divuni_guided\\screens.jsonl  12-06/07 全流程逐帧（只 texts）

两类条目：
    origin="manual"    人工确认过的真值（含今天所有事故读法）
    origin="harvested" 从真机录制采集，**锁定当前行为**（防退化）；locked=true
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
CORPUS = os.path.join(REPO, "tests", "data", "ocr_corpus.jsonl")
SHOTS = r"D:\_GAME_miHoYoAutomation\debug_shots"

STAGE_RE = re.compile(r"[（(]?\s*(\d{1,2})\s*[/／]\s*(\d{1,2})\s*[)）]?\s*第.位面")


def load() -> list[dict]:
    if not os.path.isfile(CORPUS):
        return []
    rows = []
    for line in io.open(CORPUS, encoding="utf-8"):
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def save(rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(CORPUS), exist_ok=True)
    with io.open(CORPUS, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _key(row: dict) -> tuple:
    return (row.get("kind"), row.get("raw"))


def _stage_fragment(joined: str) -> str | None:
    """从整屏 OCR（`|` 连接）里切出**阶段行那一小段**。

    阶段行有时被 OCR 切成两个字段（`(6/13)` + `第二位面-战斗`），这时要把后一段接上。
    """
    fields = [f for f in (joined or "").split("|")]
    for i, f in enumerate(fields):
        if not STAGE_RE.search(f):
            continue
        frag = f.strip()
        if "位面" not in frag and i + 1 < len(fields):
            frag = frag + fields[i + 1].strip()
        return frag[:40]
    return None

def _stage_expect(raw: str) -> dict | None:
    """从原始串里**独立地**取数字（不调 runner，避免自我确认）。"""
    m = STAGE_RE.search(raw)
    if not m:
        return None
    cur, total = int(m.group(1)), int(m.group(2))
    if not (1 <= cur <= total <= 20):
        return None
    return {"cur": str(cur), "total": str(total)}


def harvest(limit: int = 400, rewrite: bool = False) -> int:
    rows = [] if rewrite else load()
    seen = {_key(r) for r in rows}
    added = 0
    skipped = 0

    # 采集时用当前 classify 与录像里记录的 state 互相印证：只有两边一致才收录。
    # 这样每条 state 行的期望值都来自**两个独立来源**（录像时的判定 + 现在的判定），
    # 不是单方面自我确认；不一致的多半是录制时 texts 只截了一部分 ⇒ 宁可跳过。
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    def push_state(texts: str, source: str, note: str, recorded_state: str) -> None:
        nonlocal added, skipped
        if not texts or len(texts) < 4 or not recorded_state or recorded_state == "unknown":
            return
        if F.classify(texts) != recorded_state:
            skipped += 1
            return
        push("state", texts[:400], source, note, recorded_state)

    def push(kind: str, raw: str, source: str, note: str, expect=None, **extra) -> None:
        nonlocal added
        if not raw or len(raw) < 4:
            return
        k = (kind, raw)
        if k in seen:
            return
        row = {"kind": kind, "raw": raw, "source": source, "note": note,
               "origin": "harvested", "locked": True}
        if expect is not None:
            row["expect"] = expect
        row.update(extra)
        rows.append(row)
        seen.add(k)
        added += 1

    # ① path_record（手动单步，带 state 与 texts）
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
            if not texts or not state or state == "unknown":
                continue
            push_state(texts, f"path_record/{sess} {rec.get('ts', '')}",
                       f"手动单步·{state}", state)
            frag = _stage_fragment(texts)
            if frag:
                push("stage", frag, f"path_record/{sess} {rec.get('ts', '')}",
                     "手动单步·阶段行", _stage_expect(frag))

    # ② state_samples（自动归档）
    idx = os.path.join(SHOTS, "state_samples", "index.jsonl")
    if os.path.isfile(idx):
        for line in io.open(idx, encoding="utf-8"):
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            state = rec.get("state") or ""
            texts = rec.get("texts") or ""
            if isinstance(texts, list):
                texts = "|".join(str(t) for t in texts)
            if not texts or not state or state == "unknown":
                continue
            push_state(texts, f"state_samples {rec.get('ts', '')}", f"自动归档·{state}", state)

    # ③ guided 全流程（只有 texts，锁阶段行解析）
    gp = os.path.join(SHOTS, "divuni_guided", "screens.jsonl")
    if os.path.isfile(gp):
        got = 0
        for line in io.open(gp, encoding="utf-8"):
            if got >= limit:
                break
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            texts = rec.get("texts") or []
            if isinstance(texts, str):
                texts = [texts]
            joined = "|".join(str(t) for t in texts)
            frag = _stage_fragment(joined)
            if frag:
                push("stage", frag, f"divuni_guided {rec.get('ts', '')}", "全流程逐帧·阶段行",
                     _stage_expect(frag))
                got += 1
    save(rows)
    if skipped:
        print(f"跳过 {skipped} 条（录像 state 与当前 classify 不一致，多半是只截了部分文字）")
    return added


def add(args) -> int:
    rows = load()
    row = {"kind": args.kind, "raw": args.raw, "source": args.source or "manual", "note": args.note or "",
           "origin": "manual"}
    if args.kind == "stage":
        row["expect"] = None if args.cur is None else {
            "cur": str(args.cur), "total": str(args.total), "station": args.station or ""}
    elif args.kind == "state":
        row["expect"] = args.state
    else:
        row["key"] = args.key
        row["expect"] = True
    if _key(row) in {_key(r) for r in rows}:
        print("已存在，跳过")
        return 0
    rows.append(row)
    save(rows)
    print(f"已追加（共 {len(rows)} 条）")
    return 0


def stats() -> int:
    from collections import Counter
    rows = load()
    print("总数:", len(rows))
    print("按 kind:", dict(Counter(r["kind"] for r in rows)))
    print("按 origin:", dict(Counter(r.get("origin", "manual") for r in rows)))
    print("按期望:", dict(Counter(str(r.get("expect"))[:20] for r in rows).most_common(8)))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="OCR 情形数据集维护")
    sub = ap.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("harvest", help="从历史录制采集")
    h.add_argument("--limit", type=int, default=400)
    h.add_argument("--rewrite", action="store_true", help="清空后重采（默认追加去重）")

    a = sub.add_parser("add", help="手工追加一条")
    a.add_argument("--kind", required=True, choices=["stage", "state", "text_hit"])
    a.add_argument("--raw", required=True)
    a.add_argument("--cur")
    a.add_argument("--total")
    a.add_argument("--station", default="")
    a.add_argument("--state")
    a.add_argument("--key")
    a.add_argument("--source")
    a.add_argument("--note")

    sub.add_parser("stats", help="统计")
    args = ap.parse_args()
    if args.cmd == "harvest":
        n = harvest(limit=args.limit, rewrite=args.rewrite)
        print(f"本次新增 {n} 条（共 {len(load())} 条）")
        return stats()
    if args.cmd == "add":
        return add(args)
    return stats()


if __name__ == "__main__":
    raise SystemExit(main())
