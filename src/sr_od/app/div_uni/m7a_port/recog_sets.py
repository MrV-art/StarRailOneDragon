# -*- coding: utf-8 -*-
"""识别集（set）：**一组图 + 参数 = 一个要认的东西**；两个 set 互喂 = 混淆矩阵。

作者 2026-12-18：「把识别某个东西这件事做成可插的 —— 给定一组图片和每张图片的
相关参数（正样本、负样本、距离、角度…）作为一个 set；另一组也作为一个 set；
这样不仅能识别门睁眼、门闭眼，也能方便地检验会不会把一个东西错误识别成另一个东西」。

第一刀（先只做**门**）：
    · 一个 set = ``tests/data/sets/<name>.set.json``：
      ``templates``（模板图路径）、``scales``（尺度）、``threshold``（阈值）、
      ``positives`` / ``negatives``（人可读的素材清单，供核对与回归）；
    · ``recognize(frame, spec)``  → 单个 set 的判定（hit / score / where）；
    · ``classify(frame, specs)``  → 在所有 set 里取最高分；最高分都不到各自的阈值 ⇒ ``"none"``；
    · ``confusion(specs, samples)`` → 混淆矩阵 + 每样本的分数与余量（margin）；
    · 评测样本 ``tests/data/sets/samples.json``：``file`` + 人标的 ``truth``。

**旁路评测**：不改任何现有判据（`_door_lock_state` 等）；这是先看「这些 set 能不能分清」。
参数（阈值 / 尺度 / 模板）来自今天实机标定（见 docs/待办.md 的门相关条目）。

用法（报告）：``python tools/dbg/confusion_report.py``
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2

_REPO = Path(__file__).resolve().parents[5]


def _abs(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (_REPO / q)


def load_sets(sets_dir: str = "tests/data/sets") -> dict:
    """读 ``<name>.set.json`` → ``{name: spec}``（按文件名排序）。"""
    d = _abs(sets_dir)
    out: dict = {}
    for p in sorted(d.glob("*.set.json")):
        spec = json.loads(p.read_text(encoding="utf-8"))
        spec.setdefault("threshold", 0.5)
        spec["_path"] = str(p)
        out[spec["name"]] = spec
    return out


def load_samples(path: str = "tests/data/sets/samples.json") -> list:
    """读评测样本：``[{"file": ..., "truth": ...}]``。"""
    d = json.loads(_abs(path).read_text(encoding="utf-8"))
    # ★ 2026-12-19：两种形状都收 —— 图像类样本是 {"samples": [...]}（recog_sets 约定）；
    #   文字类（prompt_text）是裸列表（recog_text 的约定）。统一在这里兜住，报告/工具不用各写一份。
    return d["samples"] if isinstance(d, dict) else d


def _imread_any(path, flag):
    """读图：走 np.fromfile + imdecode —— **Windows 下 cv2.imread 打不开中文路径**（事件语料全是中文名）。"""
    import numpy as _np

    try:
        buf = _np.fromfile(str(path), dtype=_np.uint8)
        return cv2.imdecode(buf, flag) if buf.size else None
    except Exception:
        return None

def _gray(img):
    if img is None:
        return None
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def match_templates(frame_bgr, templates, scales) -> dict:
    """在 ``templates`` × ``scales`` 上找最高分（`TM_CCOEFF_NORMED`）。

    返回 ``{"score", "template", "scale", "where": (x, y, w, h)}``（参考空间=帧本身，4K）。
    """
    gray = _gray(frame_bgr)
    if gray is None or gray.size == 0:
        return {"score": 0.0, "template": None, "scale": None, "where": None}
    fh, fw = gray.shape[:2]
    best_score, best = -1.0, {"template": None, "scale": None, "where": None}
    for tp in (templates or []):
        t0 = _imread_any(_abs(tp), cv2.IMREAD_GRAYSCALE)
        if t0 is None:
            continue
        for sc in (scales or [1.0]):
            tw, th = int(round(t0.shape[1] * float(sc))), int(round(t0.shape[0] * float(sc)))
            if tw < 8 or th < 8 or tw > fw or th > fh:
                continue
            t = cv2.resize(t0, (tw, th), interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if float(mx) > best_score:
                best_score = float(mx)
                best = {"template": tp, "scale": float(sc),
                        "where": (int(loc[0]), int(loc[1]), int(tw), int(th))}
    out = dict(best)
    out["score"] = round(max(best_score, 0.0), 4)
    return out


def _recognize_detector(frame_bgr, spec: dict) -> dict:
    """``kind=detector``：**委托给生产检测器**（`detector` 字段选谁）。

    · ``event_frame`` → `event_templates.find_event_boxes(frame, kind='in_run')`：
      通用画框（YOLO 检测画框 + 材质校验），**不依赖「是哪幅画」**。
    分数只有 0/1（检出/没检出）。
    """
    det = str(spec.get("detector") or "event_frame")
    boxes = []
    if det == "event_frame":
        from sr_od.app.div_uni.m7a_port import event_templates as _ET

        boxes = _ET.find_event_boxes(frame_bgr, kind="in_run")
    elif det == "weekly_unclaimed":
        # 2026-12-19：周奖励「积分奖励」页的未领红 `!`（`weekly_claim.unclaimed_tier_indexes`）。
        from sr_od.app.div_uni.m7a_port import weekly_claim as _WC

        boxes = list(_WC.unclaimed_tier_indexes(frame=frame_bgr) or [])
    elif det == "enemy_nameplate":
        # 2026-12-19（识别集第十一组）：顶部敌人名牌 —— 委托生产 `runner._see_enemy()`
        #   （= 模板 nameplate_bar/z + OCR 两级，OR 起来；实测快模板单走 27/30，漏 3 张 boss 名牌）。
        #   帧用 _frame_grab 注入。
        from sr_od.app.div_uni.m7a_port import runner as _R

        _old_grab = _R._frame_grab
        _R._frame_grab = lambda *a, **k: frame_bgr   # noqa: E731
        try:
            _nm_hit = bool(_R._see_enemy())
        finally:
            _R._frame_grab = _old_grab
        boxes = [True] if _nm_hit else []
    elif det in ("choice_badge", "choice_green"):
        # 2026-12-19（识别集第十三组）：选择页卡面右上角标记 —— 输入是**整张卡的裁片**，
        #   rect=(0,0,w,h)（MARK_ROI 本来就是相对卡的）。委托 choice.mark_tier / green_ratio。
        from sr_od.app.div_uni.m7a_port import choice as _CH

        _h, _w = frame_bgr.shape[:2]
        _rect = (0, 0, _w, _h)
        if det == "choice_badge":
            _t, _s, _w2 = _CH.mark_tier(frame_bgr, _rect)
            boxes = [True] if _t >= 1 else []
        else:
            _g = _CH.green_ratio(frame_bgr, _rect)
            boxes = [True] if _g >= _CH.GREEN_MIN_RATIO else []
    elif det in ("auto_battle_off", "speed_on", "speed_off", "speed_slashed"):
        # 2026-12-20（作者实机素材）：自动战斗 off / 二倍速 on·off·slashed —— 委托 battle_ui 的状态函数
        from sr_od.app.div_uni.m7a_port import battle_ui as _BU

        if det == "auto_battle_off":
            _st, _sc = _BU.auto_battle_state(frame_bgr)
            _want = "off"
        else:
            _st, _sc = _BU.speed_state(frame_bgr)
            _want = det[len("speed_"):]
        boxes = [True] if _st == _want else []
    elif det == "auto_battle_on":
        # 2026-12-20（识别集第十九组）：自动战斗「金黄开启态」—— 委托 `battle_ui.auto_battle_state`
        #   （== "on" 才算；off=白色图标 → unknown）。
        from sr_od.app.div_uni.m7a_port import battle_ui as _BU

        _ab_state, _ab_sc = _BU.auto_battle_state(frame_bgr)
        boxes = [True] if _ab_state == "on" else []
    elif det in ("ui_icon_guide", "ui_icon_planet_void"):
        # 2026-12-20（识别集第十八组）：UI 字形图标（`ui_icons.find_icon`，形状掩码、不吃底色）。
        from sr_od.app.div_uni.m7a_port import ui_icons as _UI

        _icon_nm = "guide" if det == "ui_icon_guide" else "planet_void"
        _icon_hit = _UI.find_icon(_icon_nm, screen_bgr=frame_bgr)
        boxes = [True] if _icon_hit is not None else []
    elif det in ("weekly_panel", "weekly_claim_btn", "weekly_claim_popup"):
        # 2026-12-20（识别集第十七组）：周奖励文字判据 —— OCR 行 → weekly_claim 的三个文本谓词
        #   （is_reward_panel / has_claim_button / is_claim_popup）。
        from sr_od.app.div_uni.m7a_port import weekly_claim as _WC
        from sr_od.app.div_uni.m7a_port import runner as _R2

        _rows_wc = _R2._ocr_frame_norm(frame_bgr)
        if det == "weekly_panel":
            _hit_wc = _WC.is_reward_panel(_rows_wc)
        elif det == "weekly_claim_btn":
            _hit_wc = _WC.has_claim_button(_rows_wc)
        else:
            _hit_wc = _WC.is_claim_popup(_rows_wc)
        boxes = [True] if _hit_wc else []
    elif det == "badge_book":
        # 2026-12-19（识别集第十六组）：「未见图鉴」黄书圆标 —— 委托 `badges.find_badges(frame)`
        #   （圆形掩码 TM_CCORR_NORMED，阈值 0.95；全屏找）。
        from sr_od.app.div_uni.m7a_port import badges as _BG

        boxes = list(_BG.find_badges(frame_bgr) or [])
    elif det == "event_pill":
        # 2026-12-19（识别集第十四组）：事件选项页的白色「确定」药丸 —— 委托
        #   `event_select.find_confirm_pill(frame)`（未选选项/文字页/其他页 → None）。
        from sr_od.app.div_uni.m7a_port import event_select as _ES

        _pill = _ES.find_confirm_pill(frame_bgr)
        boxes = [True] if _pill is not None else []
    elif det == "event_title":
        # 2026-12-19（识别集第十二组）：事件标题牌 —— 委托生产 `runner._find_event_titles(bgr=frame)`
        #   （顶部 497px 带、黑底白字、event_mask 扣 UI；检出 ≥1 个算 hit）。
        from sr_od.app.div_uni.m7a_port import event_templates as _ET
        from sr_od.app.div_uni.m7a_port import runner as _R

        try:
            _boxes = _ET.find_event_boxes(frame_bgr, kind="in_run")
        except Exception:                        # noqa: BLE001
            _boxes = []
        # ★ 2026-12-20（作者裁定 A）：画框锚定 + 21∪40（与生产同一调用口径）
        _titles = _R._find_event_titles(bgr=frame_bgr, boxes=_boxes) or []
        boxes = list(_titles)
    score = 1.0 if boxes else 0.0
    thr = float(spec.get("threshold", 0.5))
    return {"hit": bool(score >= thr), "score": score, "template": det,
            "scale": None, "where": (boxes[0] if boxes else None),
            "name": spec.get("name")}


def recognize(frame_bgr, spec: dict) -> dict:
    """单个 set 的判定：``{hit, score, template, scale, where, name}``。"""
    if str(spec.get("kind") or "template") == "detector":
        return _recognize_detector(frame_bgr, spec)
    m = match_templates(frame_bgr, spec.get("templates", []), spec.get("scales", [1.0]))
    thr = float(spec.get("threshold", 0.5))
    m["hit"] = bool(m["score"] >= thr)
    m["name"] = spec.get("name")
    return m


def classify(frame_bgr, specs: dict) -> dict:
    """在所有 set 里取最高分；最高分不到自己阈值 ⇒ ``"none"``。

    返回 ``{"label", "best", "score", "margin", "scores"}``；``margin`` = 最高 - 次高
    （对「像不像两个东西都命中」的混淆很敏感）。
    """
    scores = {n: recognize(frame_bgr, s) for n, s in specs.items()}
    if not scores:
        return {"label": "none", "best": None, "score": 0.0, "margin": None, "scores": {}}
    best_name = max(scores, key=lambda n: scores[n]["score"])
    b = scores[best_name]
    vals = sorted((v["score"] for v in scores.values()), reverse=True)
    margin = round(vals[0] - vals[1], 4) if len(vals) > 1 else None
    return {"label": best_name if b["hit"] else "none", "best": best_name,
            "score": b["score"], "margin": margin,
            "scores": {k: v["score"] for k, v in scores.items()}}


def confusion(specs: dict, samples: list) -> dict:
    """把每个样本喂给全部 set ⇒ 混淆矩阵 + 每样本明细。

    ``labels`` = set 名 + ``"none"``；矩阵 ``matrix[truth][pred]``。
    """
    labels = list(specs.keys()) + ["none"]
    matrix = {t: {p: 0 for p in labels} for t in labels}
    rows = []
    for s in samples:
        truth = str(s.get("truth"))
        img = _imread_any(_abs(s["file"]), cv2.IMREAD_COLOR)
        if img is None:
            rows.append({"file": s["file"], "truth": truth, "pred": "MISSING",
                         "score": None, "margin": None, "scores": {}})
            continue
        res = classify(img, specs)
        rows.append({"file": s["file"], "truth": truth, "pred": res["label"],
                     "score": res["score"], "margin": res["margin"], "scores": res["scores"]})
        if truth in matrix and res["label"] in matrix[truth]:
            matrix[truth][res["label"]] += 1
    hit = sum(1 for r in rows if r["pred"] == r["truth"])
    return {"labels": labels, "matrix": matrix, "rows": rows,
            "correct": hit, "total": len(rows)}


def format_report(rep: dict) -> str:
    """把 ``confusion()`` 的结果排成文本表（人看 / 贴日志用）。"""
    labels = rep["labels"]
    w = max(len(x) for x in labels + ["truth"] + [Path(r["file"]).name for r in rep["rows"]]) + 2
    out = []
    out.append(("truth \\ pred").ljust(w) + "".join(x.rjust(w) for x in labels))
    for t in labels:
        out.append(t.ljust(w) + "".join(str(rep["matrix"][t][p]).rjust(w) for p in labels))
    out.append("")
    for r in rep["rows"]:
        sc = " ".join("%s=%.3f" % (k, v) for k, v in (r.get("scores") or {}).items())
        out.append("%-28s truth=%-11s pred=%-11s score=%s margin=%s  %s" % (
            Path(r["file"]).name, r["truth"], r["pred"], r.get("score"), r.get("margin"), sc))
    out.append("correct %d/%d" % (rep["correct"], rep["total"]))
    return "\n".join(out)
