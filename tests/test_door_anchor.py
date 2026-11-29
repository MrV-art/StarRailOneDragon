# -*- coding: utf-8 -*-
"""门检测回归：**斜视角**（作者 2026-11-29 的 B 方案：锚点眼 + 相似变换 + 门缝验证）。

背景
    斜视角下两只眼的模板分不对称（实测 0.715 / 0.693 或 0.69 / 0.60），
    旧实现要求"两只眼都 ≥0.65 才能配对" ⇒ 整扇门漏检（转视角后门偏到边缘时最明显）。
    现在：严格配对失败时，用**锚点眼 + 距离/偏角假设（相似变换）+ 门缝暗度验证**再捞一次。

fixture
    · 正例：门睁眼且在画面内
        debug/shots/pi_result.png        （门居中，中心 x≈1004，宽 149）
        debug/shots/turn_move_only.png   （门偏到最左，中心 x≈99，宽 198，斜视角）
    · 负例：门闭眼（睡眠状态）或无门 —— r68 系列
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

ENEMY_FX = ROOT / "tools" / "dbg" / "fixtures" / "vision" / "enemy"
POS = [ROOT / "debug" / "shots" / "pi_result.png",
       ROOT / "debug" / "shots" / "turn_move_only.png"]


def _load(p: Path):
    if not p.is_file():
        return None
    return cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def test_door_open_eyes_detected() -> None:
    from sr_od.app.div_uni.m7a_port import runner as R

    for p in POS:
        img = _load(p)
        if img is None:
            continue
        box = R._find_door_by_eyes(bgr=img)
        assert box is not None, f"{p.name} 门睁眼却没检出（斜视角回归）"
        w = box[1][0] - box[0][0]
        assert 60 <= w <= 500, f"{p.name} 门宽异常: {w}"


def test_closed_eye_door_rejected() -> None:
    """门闭眼（睡眠状态）= 事件没做完 ⇒ 不应被当成可走的门。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    for p in sorted((ENEMY_FX / "positive").glob("*.jpg")):
        img = _load(p)
        if img is None:
            continue
        box = R._find_door_by_eyes(bgr=img)
        assert box is None, f"{p.name} 闭眼门被误判为可走门"


def test_no_door_frames_rejected() -> None:
    from sr_od.app.div_uni.m7a_port import runner as R

    for p in sorted((ENEMY_FX / "negative").glob("*.jpg")):
        img = _load(p)
        if img is None:
            continue
        assert R._find_door_by_eyes(bgr=img) is None, f"{p.name} 无门却误检"
