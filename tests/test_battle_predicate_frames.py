# -*- coding: utf-8 -*-
"""战斗判据的**离线**回归（作者 2026-12-10：战斗已结束，测试用离线帧做）。

做法：对每张真机帧，裁出「屏幕下沿 25%」条带 → 真 OCR → 交给
`runner._battle_now_from_texts()` → 断言结果符合该帧的实际情形。

帧清单（都在 tests/data/，来源见 docs/状态素材索引.md）：
    战斗中·终结技动画   battle_ult_animation.png          → 期望 True
    局内·战斗区·非战斗  20261210-122850_in_run_battle.jpg  → 期望 False
    局内·战斗区·非战斗  battle_area_6_13_4k.jpg            → 期望 False
    局内·暂停面板       20261209-235936_pause.jpg          → 期望 False
    （大世界/菜单/指南等界面同理，取几张有代表性的）

为什么要 OCR 而不是直接写死文本：判据的入口是「底部条带文字」，
这里连"取哪块、多大、OCR 出什么"一起测，才算端到端离线回归。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

#: (文件名, 期望是否在战斗中)
CASES = [
    ("battle_ult_animation.png", True),          # 终结技过场：无战技点，有「我方行动中」
    ("20261210-122850_in_run_battle.jpg", False),  # 开怪前的战斗区（还没进战）
    ("battle_area_6_13_4k.jpg", False),          # 同上，另一帧
    ("20261209-235936_pause.jpg", False),        # 暂停面板
    ("20261210-082458_menu.jpg", False),         # 手机菜单
    ("20261210-082458_guide.jpg", False),        # 指南页
]


def _cv2():
    return pytest.importorskip("cv2")


def _ocr_engine():
    """拿项目的 OCR 引擎（不可用就 skip）。"""
    pytest.importorskip("onnxocr")
    from sr_od.app.div_uni.m7a_compat.automation import Automation

    eng = Automation()
    try:
        eng._ocr  # noqa: B018  触发懒加载
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"OCR 引擎不可用：{exc}")
    return eng


def _bottom_text(eng, path: Path) -> str:
    cv2 = _cv2()
    img = cv2.imread(str(path))
    assert img is not None, f"读不出：{path}"
    h = img.shape[0]
    # 与生产判据一致：只看屏幕下沿 25%
    strip = img[int(h * 0.75):, :]
    try:
        results = eng._ocr.recognize(strip)
    except Exception:  # noqa: BLE001
        return ""
    return "|".join(t for _b, (t, _s) in results)


@pytest.mark.parametrize("name,expected", CASES, ids=[c[0] for c in CASES])
def test_battle_predicate_on_real_frames(name, expected):
    from sr_od.app.div_uni.m7a_port import runner as R

    path = _HERE / "data" / name
    if not path.is_file():
        pytest.skip(f"缺帧：{name}")
    eng = _ocr_engine()
    bottom = _bottom_text(eng, path)
    got = R._battle_now_from_texts(bottom)
    assert got is expected, f"{name}: 期望 {expected} 实际 {got}｜底部条带={bottom[:120]}"


def test_ult_frame_has_action_cue_not_skill_point():
    """作者指出的场景要钉住：终结技帧**没有**「战技点」，但有「行动中」。"""
    path = _HERE / "data" / "battle_ult_animation.png"
    if not path.is_file():
        pytest.skip("缺终结技帧")
    bottom = _bottom_text(_ocr_engine(), path)
    assert "战技点" not in bottom, f"这帧不该有战技点：{bottom[:120]}"
    assert ("我方行动中" in bottom) or ("敌方行动中" in bottom), f"应能读到行动中：{bottom[:120]}"
