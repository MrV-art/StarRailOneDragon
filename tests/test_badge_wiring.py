# -*- coding: utf-8 -*-
"""③ 断言：书标优先必须真的生效（离线，用已有帧）。

检查三件事：
    1) `du_templates/badge_book.png` 存在（启动日志「缺 1 张」应消失）
    2) `div_uni_auto._badge_column()` 存在且**不再**直接调 find_template('badge_book.png')
    3) 有书标的帧 ⇒ `badges.find_badges` 命中，且列坐标与卡片列对齐（能选出那一列）
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_badge_template_exists():
    tpl = _ROOT / "assets" / "m7a" / "images" / "du_templates" / "badge_book.png"
    assert tpl.is_file(), "du_templates/badge_book.png 不存在（启动会报「缺 1 张」）"
    assert tpl.stat().st_size > 1000, "模板文件太小，可能是空图"


def test_div_uni_auto_uses_badges_module():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py").read_text(encoding="utf-8")
    assert "def _badge_column(" in src, "缺收口函数 _badge_column"
    # 只检查**真正的调用形态**（文档/注释里提到名字不算）
    bad_call = "find_template(os.path.join(TPL_DIR, 'badge_book.png')"
    assert bad_call not in src, "还有直接 find_template('badge_book.png') 调用"


def test_badge_detection_works_on_real_frame():
    """有书标的帧必须命中；坐标换算到 4K 后应落在卡片列附近。"""
    cv2 = pytest.importorskip("cv2")
    frame = _HERE / "data" / "badge_book_frame.jpg"
    if not frame.is_file():
        pytest.skip("缺书标帧素材")
    from sr_od.app.div_uni.m7a_port import badges as B

    img = cv2.imread(str(frame))
    assert img is not None
    hits = B.find_badges(img)
    assert hits, "书标帧上没检出圆标（模板/阈值退化？）"
    cx, cy, score = hits[0]
    assert score >= 0.9, f"得分过低 {score:.2f}，可能是误检"
    # 书标在**卡片右上角**（不是列中心）⇒ 判据：它必须落在某一张卡的范围里
    from sr_od.app.div_uni.m7a_port import choice as CH

    rects = CH.card_rects(img)
    bx, by = int(cx) * 2, int(cy) * 2          # 归一化(1920) → 4K
    inside = [i for i, (x1, y1, x2, y2) in enumerate(rects)
              if x1 - 40 <= bx <= x2 + 40 and y1 - 40 <= by <= y2 + 40]
    assert inside, f"书标 4K({bx},{by}) 不落在任何卡内：rects={rects}"


def test_badge_column_returns_none_without_badge():
    """没有书标时必须返回 None（调用方才知道要退化到第 1 张）。"""
    cv2 = pytest.importorskip("cv2")
    from sr_od.app.div_uni.m7a_port import badges as B

    blank = None
    for name in ("20261210-082458_menu.jpg", "20261210-082458_guide.jpg"):
        f = _HERE / "data" / name
        if f.is_file():
            blank = cv2.imread(str(f))
            break
    if blank is None:
        pytest.skip("缺无书标帧")
    assert B.find_badges(blank) == [], "无书标帧上检出了圆标（误检）"
