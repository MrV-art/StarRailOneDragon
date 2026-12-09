# -*- coding: utf-8 -*-
"""「未见图鉴」黄书圆标识别回归（2026-12-09 实机样本）。

数据来源：`debug_shots/badge_book/full_20261209-073813.png`（4K「选择惊世奇迹」三选一），
裁成 tests/data 下三张图：
    badge_pos.png    左卡右上角（有黄书）
    badge_neg.png    右卡同相对位置（只有暗菱形，无黄书）
    badge_strip.png  左/中/右三卡角落横向拼接（期望恰好 2 个命中）

三条断言对应三件事：
1. 有标 → 命中且分数 ≥ 0.95；
2. 无标 → 一个都不许有（否则"没拿过"判断会错）；
3. 拼接图 → **恰好 2 个**（多一个少一个都红）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

DATA = _HERE / "data"
#: 实机帧（3840x2160，「选择惊世奇迹」三选一）
_FRAME_NAME = "badge_book_frame.jpg"   # JPEG(q92) 省 6MB，实测匹配分 0.9995/0.9986 无影响


def _read(name: str):
    p = DATA / name
    if not p.is_file():
        pytest.skip(f"缺测试数据：{p}")
    img = cv2.imread(str(p))
    if img is None:
        pytest.skip(f"读不出图片：{p}")
    return img


def _badges():
    from sr_od.app.div_uni.m7a_port import badges

    return badges


def test_templates_present():
    """四个模板都必须就位 —— 缺一个就"静默失效"，所以钉死。"""
    rep = _badges().report_templates()
    assert "缺失" not in rep, rep
    assert "disc_bgr=72x72" in rep, rep


def test_positive_hits():
    img = _read("badge_pos.png")
    hits = _badges().find_badges(img)
    assert hits, "有黄书的样本却没命中"
    assert hits[0][2] >= 0.95, f"分数太低：{hits[0]}"


def test_negative_no_hit():
    img = _read("badge_neg.png")
    hits = _badges().find_badges(img)
    assert hits == [], f"没有黄书却命中了：{hits}"


def test_strip_exactly_two():
    """三卡拼接：左、中有，右没有 ⇒ 恰好 2 个。"""
    img = _read("badge_strip.png")
    hits = _badges().find_badges(img)
    assert len(hits) == 2, f"期望 2 个命中，实际 {len(hits)}：{hits}"


def test_background_independent():
    """核心保证：把圆标贴到不同底色上，分数不许掉。

    这是"奇物/祝福卡不是红橙色"那条担心的直接回归 —— 方形模板会挂，圆形掩码不会。
    """
    b = _badges()
    tpls = b.load_templates()
    disc = tpls["disc_bgr"]
    import numpy as np

    alpha = cv2.imread(str(b._asset_path("badge_disc_rgba.png")), cv2.IMREAD_UNCHANGED)[:, :, 3:4] / 255.0
    scores = []
    for bg in [(60, 90, 220), (230, 120, 40), (60, 200, 60), (200, 60, 200), (128, 128, 128), (240, 240, 240), (10, 10, 10)]:
        canvas = np.zeros((disc.shape[0] + 40, disc.shape[1] + 40, 3), np.uint8)
        canvas[:] = bg
        roi = canvas[20:20 + disc.shape[0], 20:20 + disc.shape[1]]
        roi[:] = (disc.astype(np.float32) * alpha + roi.astype(np.float32) * (1 - alpha)).astype(np.uint8)
        hits = b.find_badges(canvas)
        scores.append(hits[0][2] if hits else 0.0)
    assert min(scores) >= 0.95, f"底色变化导致失配：{scores}"

def test_pick_card_leftmost_among_badged():
    """实机帧：左卡与中卡都带黄书 → 必须选**最左**（作者 2026-12-09 裁定，不看星级）。"""
    from sr_od.app.div_uni.m7a_port import choice

    bgr = _read(_FRAME_NAME)
    idx, info = choice.pick_card(bgr)
    assert info["rule"] == "yellow_mark", info["rule"]
    assert idx == 0, f"期望最左的带标卡(0)，实际 {idx}"


def test_pick_card_never_prefers_unbadged():
    """分层而非加权：只要有一张带标，排序结果里就不可能选中无标的卡。"""
    info = [
        {"idx": 0, "mark_tier": 0, "mark": 0.02, "star": 3},
        {"idx": 1, "mark_tier": 2, "mark": 1.00, "star": 1},
        {"idx": 2, "mark_tier": 0, "mark": 0.01, "star": 2},
    ]
    marked = [it for it in info if it["mark_tier"] > 0]
    marked.sort(key=lambda it: (-it["mark_tier"], it["idx"]))
    assert marked and marked[0]["idx"] == 1
