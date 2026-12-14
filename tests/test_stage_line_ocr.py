# -*- coding: utf-8 -*-
"""阶段行 OCR 回归：**1920 归一化帧**上必须解析出「第二位面-战斗」。

由来（2026-12-10 实机）：
截图管线把所有帧归一化到 1920x1080（screenshot.py:306），阶段行条带只有 614x**59** px，
ppocrv5 掉字 ⇒ `_parse_stage` 恒 None ⇒ 战斗区判不出来、过区判定失效、
`_area_needs_engage_first()` 恒 False（战斗分支永远不触发）。

修法：`_OcrEngine.recognize()` 入口加**最小字高保护**（MIN_TEXT_PX=80，小图自动放大）。
本测试用真机帧锁定这条，谁改截图尺度/OCR 预处理都会红。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _p in (_ROOT / "src", _ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

FRAME = _HERE / "data" / "stage_line_6_13_battle.jpg"
CROP = (0.0, 0.005, 0.32, 0.055)      # runner.IN_RUN_LINE_CROP


def _cv2():
    import cv2

    return cv2


@pytest.fixture(scope="module")
def engine():
    from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

    return _OcrEngine()


def _strip(at_1920: bool):
    cv2 = _cv2()
    if not FRAME.is_file():
        pytest.skip(f"缺真机帧：{FRAME}")
    img = cv2.imread(str(FRAME))
    assert img is not None, "帧读不出"
    h, w = img.shape[:2]
    x1, y1 = int(CROP[0] * w), int(CROP[1] * h)
    x2, y2 = x1 + int(CROP[2] * w), y1 + int(CROP[3] * h)
    strip = img[y1:y2, x1:x2]
    if at_1920:
        strip = cv2.resize(strip, (max(1, int(strip.shape[1] * 1920 / w)),
                                   max(1, int(strip.shape[0] * 1080 / h))),
                           interpolation=cv2.INTER_AREA)
    return strip


def _text(engine, strip) -> str:
    res = engine.recognize(strip)
    return "".join(b[1][0] for b in res if b[1][1] >= 0.5).strip()


def test_min_text_px_guard_upscales_small_square(engine):
    """小方块（宽高都不大）必须被放大到 MIN_TEXT_PX 以上。"""
    c = _cv2()
    square = c.resize(_strip(at_1920=True), (60, 30), interpolation=c.INTER_AREA)
    up = engine._maybe_upscale(square)
    assert up.shape[0] >= engine.MIN_TEXT_PX, f"放大后仍只有 {up.shape[0]}px"


def test_min_text_px_guard_skips_thin_strip(engine):
    """★ 2026-12-10 实机：**细长条带不许放大**（放大后 ppocrv5 反而读空）。

    阶段行条带 614x59（宽高比 10.4）；放大 2x 后引擎返回 [] 或只剩后半段，
    而原图能完整读出「·（6/13）第二位面-战斗」。
    """
    c = _cv2()
    strip = _strip(at_1920=True)
    thin = c.resize(strip, (614, 59), interpolation=c.INTER_AREA)
    up = engine._maybe_upscale(thin)
    assert up.shape[:2] == thin.shape[:2], f"细长条带被放大了：{thin.shape} → {up.shape}"


def test_stage_line_parses_at_1920(engine):
    """**关键回归**：1920 归一化帧（真实管线输入）必须解析出 6/13 第二位面-战斗。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    strip = _strip(at_1920=True)
    raw = _text(engine, strip)
    norm = R._norm_stage_text(raw)
    parsed = R._parse_stage(norm) if norm else None
    assert parsed == ("6", "13", "?", "战斗"), f"1920 帧解析失败：raw={raw!r} norm={norm!r} parsed={parsed}"


def test_stage_line_parses_at_4k(engine):
    """4K 原图也应通过（防止"为了 1920 修好、反而弄坏 4K"）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    strip = _strip(at_1920=False)
    raw = _text(engine, strip)
    norm = R._norm_stage_text(raw)
    parsed = R._parse_stage(norm) if norm else None
    assert parsed == ("6", "13", "?", "战斗"), f"4K 帧解析失败：raw={raw!r} parsed={parsed}"


def test_battle_area_needs_engage():
    """派生断言：解析成功后，战斗区必须被判成"要先开怪"。"""
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import station_policy as SP

    assert "战斗" in R.BATTLE_AREA_TYPES
    assert SP.rank("战斗") <= SP.rank("异常")

def test_garbled_stage_is_rejected():
    """★ 2026-12-10：解析不出的残串必须被拒绝（以前会原样返回，害上层误判）。"""
    from sr_od.app.div_uni.m7a_port import runner as runner
    # 实测残串：缺左括号、斗→汇、两段糊在一起
    assert runner._parse_stage("6/13)第一位面战汇") is None
    # ★ 2026-12-14 更正：这条原来写「必须 None」，其实它是靠**全角括号不被正则接受**才过的。
    #   作者 2026-12-10 的决定是「区域名 OCR 认不出**不再丢整行**」（进度只用数字），
    #   所以正确期望是：括号归一后能解析，但**区域名为空**（`_canon_station('战')` → None ⇒ ""）。
    assert runner._parse_stage("（6/13）第二位面-战") == ("6", "13", "?", "")
    assert runner._parse_stage("") is None
    # 合法帧仍然通过
    # 注意：_parse_stage 吃的是**归一化后**的文本（_stage_text 内部先归一化）
    assert runner._parse_stage(runner._norm_stage_text("（6/13）第二位面-战斗")) == ("6", "13", "?", "战斗")
