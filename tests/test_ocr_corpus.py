# -*- coding: utf-8 -*-
"""OCR 情形数据集回归：把「遇到过的每一种读法」都跑一遍。

数据集：`tests/data/ocr_corpus.jsonl`（每行一条真机实录）
    kind=stage     阶段行原始 OCR  →  _parse_stage 结果必须等于 expect（None=无效读）
    kind=state     整屏 OCR（| 连接）→  ui_flow.classify 必须等于 expect
    kind=text_hit  归一化后必须命中 key

新增条目：用 `python tools/dbg/ocr_corpus.py add --kind stage --raw "..." --expect-cur 7 ...`
（或直接往 jsonl 追加一行，字段见下）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

CORPUS = _HERE / "data" / "ocr_corpus.jsonl"


def _load() -> list[dict]:
    if not CORPUS.is_file():
        return []
    rows = []
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


ROWS = _load()
IDS = [f"{i:02d}-{r['kind']}-{r['note'][:14]}" for i, r in enumerate(ROWS)]


def test_corpus_not_empty():
    assert len(ROWS) >= 20, f"数据集太小（{len(ROWS)} 条）—— 遇到新情形请追加"


@pytest.mark.parametrize("row", ROWS, ids=IDS)
def test_corpus_row(row):
    from sr_od.app.div_uni.m7a_port import runner as R

    kind = row["kind"]
    raw = row["raw"]

    if kind == "stage":
        got = R._parse_stage(R._norm_stage_text(raw))
        want = row["expect"]
        if want is None:
            assert got is None, f"{raw!r} 应为无效读，实际 {got}"
        else:
            assert got is not None, f"{raw!r} 解析失败：{got}"
            assert got[0] == want["cur"] and got[1] == want["total"], f"进度数字错：{got} vs {want}"
            # 采集来的条目只锁数字（区域名由 OCR 决定，不在真值范围内）
            if "station" in want:
                assert got[3] == want["station"], f"区域名错：{got[3]!r} vs {want['station']!r}"
    elif kind == "state":
        from sr_od.app.div_uni.m7a_port import ui_flow as F

        assert F.classify(raw) == row["expect"], f"{raw[:40]!r} 状态判定不符"
    elif kind == "text_hit":
        from sr_od.app.div_uni.m7a_port.ocr_text import normalize

        assert row["key"] in normalize(raw), f"归一化后未命中 {row['key']!r}：{normalize(raw)!r}"
    else:
        pytest.fail(f"未知 kind={kind!r}")
