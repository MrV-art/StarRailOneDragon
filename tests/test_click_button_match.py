# -*- coding: utf-8 -*-
"""**按钮点击匹配**离线用例（作者 2026-11-30：「离线测试完全没跑出来吗」——确实没覆盖）

为什么之前没抓到：仿真台的按钮文字都是干净的 `"确认"`，精确匹配永远成功；
真实 OCR 会读出 `"✕ 确认"`、`"确认 "`、`"取消"`，甚至把正文 `"积分，确定继续进度吗？"` 读进来。
本用例把这类**真实 OCR 字符串**逐个钉死。

规则（`_click_reset_button`）：
  · 默认 `exact=True`：必须去空白后完全相等；
  · `exact=False` 时必须同时给 `max_len`（防止点正文）和 `exclude`（防止点取消）；
  · 永远不许点正文/取消。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

#: 真实弹窗那一帧的 OCR 结果（含图标、正文、取消）
DIALOG_ROWS = [
    ("提示", 0.50, 0.45),
    ("当前存档非本周演算进度，进度所在玩法已过期", 0.50, 0.53),
    ("积分，确定继续进度吗？", 0.50, 0.58),
    ("取消", 0.45, 0.62),
    ("✕ 确认", 0.61, 0.62),
]
FULL = (0.0, 0.0, 1.0, 1.0)


def _ocr_available() -> bool:
    """闸门里那套 python 可能没装 onnxruntime ⇒ 需要真 OCR 的用例要跳过而不是误报失败。"""
    try:
        import onnxocr  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except Exception:            # noqa: BLE001
        return False


@pytest.fixture()
def spy(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list = []
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(DIALOG_ROWS))
    monkeypatch.setattr(R, "_send_click_norm",
                        lambda rx, ry: calls.append((round(rx, 3), round(ry, 3))))
    return R, calls


def test_exact_does_not_click_decorated_button(spy):
    """精确匹配：`✕ 确认` 不该被当成「确认」（这就是真机点不到的原因之一）。"""
    R, calls = spy
    assert R._click_reset_button("确认", FULL) is False
    assert not calls


def test_fuzzy_clicks_decorated_button(spy):
    """宽松匹配（限长 4 + 排除取消）：`✕ 确认` 必须点中，且坐标正确。"""
    R, calls = spy
    ok = R._click_reset_button("确认", FULL, exact=False, max_len=4, exclude=("取消",))
    assert ok is True
    assert calls == [(0.61, 0.62)], f"点错位置：{calls}"


def test_fuzzy_never_clicks_body_text(spy):
    """宽松匹配也不许点正文（正文远长于 4 个字）。"""
    R, calls = spy
    assert R._click_reset_button("继续进度", FULL, exact=False, max_len=4) is False
    assert R._click_reset_button("确定继续进度", FULL, exact=False, max_len=4) is False
    assert not calls


def test_fuzzy_never_clicks_cancel(spy):
    """排除词生效：不许点「取消」。"""
    R, calls = spy
    assert R._click_reset_button("取消", FULL, exact=False, max_len=4,
                                 exclude=("取消",)) is False
    assert not calls


@pytest.mark.skipif(not _ocr_available(), reason="OCR 引擎不可用（缺 onnxruntime）")
def test_real_dialog_fixture_is_du_confirm_and_clickable():
    """真实截图：必须是 du_confirm，且「确认」可被宽松匹配点到。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    p = ROOT / "tests" / "fixtures" / "ui" / "du_confirm__实机采集.png"
    if not p.is_file():
        pytest.skip("缺 du_confirm 用例图")
    frame = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert R._screen_kind(frame) == "du_confirm"

    rows = R._ocr_frame_norm(frame)
    hit = [t for (t, _x, _y) in rows if "确认" in t]
    assert hit, f"这张图里 OCR 没读到「确认」：{[t for (t, _x, _y) in rows][:8]}"
