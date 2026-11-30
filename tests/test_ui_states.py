# -*- coding: utf-8 -*-
"""离线 UI 状态回归（作者 2026-11-30 要求：把截图当测试用例先跑一遍）

`debug/fixtures/ui/` 下每个 png 都是实机抓到的真实界面，文件名约定 `<期望状态>__<说明>.png`。
本测试对每张图跑 `_screen_kind(bgr=frame)`，断言判定正确。

好处：重置/过门这些"看屏幕文字"的判据改动后，**不用开游戏**就能知道有没有退化。
加用例：把截图丢进目录并按约定命名即可。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "ui"
sys.path.insert(0, str(ROOT / "src"))

STATES = ("in_run", "pause", "du_home", "du_confirm", "phone_menu",
          "world_entrance", "terminal", "unknown")


def _ocr_available() -> bool:
    """这套用例要真跑 OCR；闸门里那个 python 可能没装 onnxruntime ⇒ 跳过而不是误报失败。"""
    try:
        import onnxruntime  # noqa: F401
        import onnxocr      # noqa: F401
        return True
    except Exception:        # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _ocr_available(),
                                reason="OCR 引擎不可用（缺 onnxruntime/onnxocr），跳过视觉用例")


def _cases():
    if not FIXTURES.is_dir():
        return []
    out = []
    for p in sorted(FIXTURES.glob("*.png")):
        exp = p.stem.split("__")[0]
        if exp in STATES:
            out.append((p, exp))
    return out


def _load(path: Path):
    import cv2
    import numpy as np

    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("path,expected", _cases(), ids=lambda v: getattr(v, "name", str(v)))
def test_screen_kind_matches_fixture(path: Path, expected: str):
    from sr_od.app.div_uni.m7a_port import runner as R

    frame = _load(path)
    assert frame is not None, f"读不了 {path}"
    got = R._screen_kind(frame)
    assert got == expected, f"{path.name}: 期望 {expected}，实际 {got}"
