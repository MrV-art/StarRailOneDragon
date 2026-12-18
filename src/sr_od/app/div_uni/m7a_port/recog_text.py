# -*- coding: utf-8 -*-
"""文字类识别集（set）：**一组模式 = 一个要认的文字标签**；两个 set 互喂 = 混淆矩阵。

作者 2026-12-18：「继续第三类（文字类）」。
和 `recog_sets`（图像模板）同一套思路，只是「像不像」换成「OCR 文本里有没有这个模式」：

    · 一个 set = ``tests/data/sets/prompt_text/prompt_<x>.set.json``：
      ``label``（真值类名）、``patterns``（OCR 的各种写法）、``priority``（同时命中谁优先）、
      ``region``（取文本的方位，0~1；仅记录/说明用，输入已是 OCR 结果）；
    · ``classify(texts, specs)`` → 在 OCR 文本列表里找命中的 set（按 priority 取第一个）；
      都不中 ⇒ ``None``（"none"）；
    · ``confusion(specs, samples)`` → 混淆矩阵 + 每样本的命中模式与文本；
    · ``format_report`` 打印矩阵。

**输入是 OCR 文本**（不是图）：与线上 `_prompt_label_ours()` 同一条 OCR 结果（`_ocr_frame_norm`）——
这里评的是「这些 pattern 能不能把 OCR 读出来的东西分清 / 不互相混淆」。

样本 ``tests/data/sets/prompt_text/samples.json``：``file`` + 人眼标过的 ``truth`` + 当时的 ``ocr_texts``。
"""
from __future__ import annotations

import json
from pathlib import Path

from sr_od.app.div_uni.m7a_port.ocr_text import normalize

_REPO = Path(__file__).resolve().parents[5]

#: 不同字体里的「中点」统一成 U+00B7（阮·梅 / 阮•梅 / 阮･梅 …）
_DOTS = str.maketrans({"\u2022": "\u00b7", "\uFF65": "\u00b7", "\u30FB": "\u00b7",
                      "\u2219": "\u00b7", "\u22C5": "\u00b7", "\u2027": "\u00b7",
                      "\u00B0": "\u00b7"})


def norm_text(s: str) -> str:
    """OCR 文本 → 可匹配形态：先走唯一实现 `ocr_text.normalize`，再统一中点字形。"""
    return normalize(s).translate(_DOTS)


def load_sets(root=None) -> list[dict]:
    """读 ``tests/data/sets/prompt_text/*.set.json``（按 priority 升序）。"""
    d = Path(root) if root else (_REPO / "tests" / "data" / "sets" / "prompt_text")
    specs = []
    for p in sorted(d.glob("*.set.json")):
        specs.append(dict(json.loads(p.read_text(encoding="utf-8")), _file=str(p)))
    specs.sort(key=lambda r: int(r.get("priority", 99)))
    return specs


def load_samples(path=None) -> list[dict]:
    p = Path(path) if path else (_REPO / "tests" / "data" / "sets" / "prompt_text" / "samples.json")
    return list(json.loads(p.read_text(encoding="utf-8")))


def recognize(texts, spec: dict) -> dict:
    """单个 set：OCR 文本里有没有该 set 的 pattern。返回 {hit, pattern, text}。"""
    pats = [norm_text(x) for x in (spec.get("patterns") or []) if x]
    for t in (texts or []):
        nt = norm_text(t or "")
        if not nt:
            continue
        for p in pats:
            if p and p in nt:
                return {"hit": True, "pattern": p, "text": nt}
    return {"hit": False, "pattern": None, "text": None}


def classify(texts, specs) -> dict:
    """在所有 set 里挑（按 priority 第一个命中的）；都不中 → None。"""
    for spec in sorted(specs, key=lambda r: int(r.get("priority", 99))):
        r = recognize(texts, spec)
        if r["hit"]:
            return {"label": spec["label"], "spec": spec, "hit": r}
    return {"label": None, "spec": None, "hit": None}


def confusion(specs, samples) -> dict:
    """真值 × 预测 混淆矩阵 + 每样本明细。"""
    labels = [s["label"] for s in specs] + ["none"]
    mat = {a: {b: 0 for b in labels} for a in labels}
    rows = []
    for smp in samples:
        truth = smp["truth"]
        c = classify(smp.get("ocr_texts") or [], specs)
        pred = c["label"] or "none"
        mat.setdefault(truth, {k: 0 for k in labels})
        mat[truth][pred] += 1
        rows.append({"file": smp.get("file"), "truth": truth, "pred": pred,
                     "hit": c["hit"]})
    correct = sum(1 for r in rows if r["truth"] == r["pred"])
    return {"labels": labels, "matrix": mat, "rows": rows, "correct": correct,
            "total": len(rows)}


def format_report(rep: dict) -> str:
    labels = rep["labels"]
    out = ["truth\\pred " + " ".join("%-8s" % l for l in labels)]
    for a in labels:
        out.append("%-10s " % a + " ".join("%-8d" % rep["matrix"].get(a, {}).get(b, 0) for b in labels))
    out.append("correct %d/%d" % (rep["correct"], rep["total"]))
    return "\n".join(out)
