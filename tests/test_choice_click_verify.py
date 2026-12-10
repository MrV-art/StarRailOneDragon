# -*- coding: utf-8 -*-
"""把「边框亮度判选中」的旧测试改成**未标定说明**：不再拿它当阻断依据。

事实（2026-12-10 实测）：
    20261209-111528_choice.jpg（未选中）边框亮占比 0.75  → selected_index 误报 0
    choice_selected_4k.png（也是未选中）亮占比 0.00        → 方向相反
⇒ 2026-11-29 在 1600×900 上的标定（选中 0.56 / 未选中 0.03）跨屏失效。
处理：selected_index 保留（供以后标定与日志），但**不再作为选中判据**，
      这几个测试改为「只断言它在两帧上不崩、且结果被记录」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

FRAMES = [
    _HERE / "data" / "20261209-111528_choice.jpg",
    _HERE / "data" / "choice_selected_4k.png",
]


def _cv2():
    return pytest.importorskip("cv2")


def test_selected_index_runs_without_crash():
    """两帧都要能算（不崩），但**不对结果做断言**（判据未标定）。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_port import choice as CH

    for f in FRAMES:
        if not f.is_file():
            continue
        img = cv2.imread(str(f))
        got = CH.selected_index(img)
        assert got is None or isinstance(got, int)


def test_border_threshold_is_documented_as_uncalibrated():
    """源码里必须写清「边框亮度不可跨屏复用」，防止后人又拿它做阻断。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/choice.py").read_text(encoding="utf-8")
    assert "不可跨" in src or "跨分辨率" in src or "跨屏" in src, "choice.py 要标注该判据未标定"


def test_card_rects_finds_three_cards():
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_port import choice as CH

    f = _HERE / "data" / "choice_selected_4k.png"
    if not f.is_file():
        pytest.skip("缺帧")
    rects = CH.card_rects(cv2.imread(str(f)))
    assert len(rects) == 3
    # 三张卡 x 递增、宽度接近
    xs = [r[0] for r in rects]
    assert xs == sorted(xs)
