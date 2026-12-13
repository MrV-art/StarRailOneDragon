# -*- coding: utf-8 -*-
"""事件选项「选中态」判定回归（作者 2026-12-14 待办）。

素材（真机 4K 帧，已入库）：
    tests/data/event_option_selected.png     选项页·**第 1 项已选中**（白色「确定」药丸 196x48 fill=0.92 @0.888,0.491）
    tests/data/event_option_page_none.png    事件剧情页·**没有选项**（只有「选择」按钮，不是白色药丸）

为什么不用裸 OCR：
    「确定」两个字在别的界面也会出现（假阳性），OCR 抖动时又读不到（假阴性 ⇒ 反复重点）。
    选中态改用**形状 + 位置**：右侧面板内近白、宽 120~400、高 25~90、填充 ≥0.8 的圆角矩形，
    并且它的 y 必须落在被点那一项的区间里。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
DATA = _HERE / "data"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _ES():
    pytest.importorskip("cv2")
    from sr_od.app.div_uni.m7a_port import event_select

    return event_select


def _img(name):
    cv2 = pytest.importorskip("cv2")
    p = DATA / name
    if not p.is_file():
        pytest.skip("缺素材 %s" % name)
    img = cv2.imread(str(p))
    assert img is not None
    return img


#: 实测：第 1 项 ❇ 在 ry≈0.568；第 2 项在其下方
OPTS_REAL = [(0.66, 0.568, "❇你想起了它的规律！先出剪刀"), (0.66, 0.655, "❇击破更危险的漏洞")]


def test_pill_found_on_selected_frame():
    ES = _ES()
    hit = ES.find_confirm_pill(_img("event_option_selected.png"))
    assert hit is not None, "选中帧里必须找到白色确定药丸"
    (rx, ry, w, h), fill = hit
    assert 120 <= w <= 400 and 25 <= h <= 90, "药丸尺寸异常：%dx%d" % (w, h)
    assert fill >= 0.8
    assert abs(rx - 0.888) < 0.02, "药丸 x 应在 0.888 附近（实测），实际 %.3f" % rx
    assert abs(ry - 0.491) < 0.02, "药丸 y 应在 0.491 附近（实测），实际 %.3f" % ry


def test_no_pill_on_story_page():
    """剧情页只有「选择」按钮（不是白色药丸）⇒ 必须返回 None，不许假阳性。"""
    ES = _ES()
    assert ES.find_confirm_pill(_img("event_option_page_none.png")) is None


def test_selected_index_maps_to_first_option():
    ES = _ES()
    assert ES.selected_index(_img("event_option_selected.png"), OPTS_REAL) == 0


def test_selected_index_none_when_no_pill():
    ES = _ES()
    assert ES.selected_index(_img("event_option_page_none.png"), OPTS_REAL) == -1


def test_selected_index_none_when_options_far_away():
    """药丸在，但选项簇离它太远（>容差）⇒ 不许硬指认某项。"""
    ES = _ES()
    far = [(0.66, 0.85, "❇很远的一项")]
    assert ES.selected_index(_img("event_option_selected.png"), far) == -1


def test_describe_is_human_readable():
    ES = _ES()
    txt = ES.describe(_img("event_option_selected.png"), OPTS_REAL)
    assert "选中态" in txt and "第 1 项" in txt


def test_runner_uses_selected_state():
    """旧路径决策里必须真的调用它（否则模板白做）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _event_option_pick")
    block = src[i:i + 2600]
    assert "event_select as _ES" in block
    assert "selected_index(" in block
