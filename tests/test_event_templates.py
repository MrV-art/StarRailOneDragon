# -*- coding: utf-8 -*-
"""**事件模板匹配的离线验证**（作者 2026-11-30：拍了两张素材，先离线跑通）

背景：事件原来只靠 YOLO（概率性，同一帧有时 0 个框、有时框住**别的东西**）⇒
居中拿到的 getter 会抖 ⇒ "居中 2 轮丢框 ⇒ 转开镜头"。门用模板匹配（确定性）所以能收敛。

离线实测（`tests/fixtures/ui/in_run__事件在正面_标题牌1.png`）：
    模板   → (287,234)-(481,498)      ← 正好套住事件本体（人工看图确认）
    YOLO   → (1219,186)-(1836,1000)   ← 一大片长椅/花丛，**认错了**
所以本用例**不用 YOLO 当真值**，改用独立的「标题牌 x」来交叉验证。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

FIXTURE = ROOT / "tests" / "fixtures" / "ui" / "in_run__事件在正面_标题牌1.png"


def _load(path: Path):
    import cv2
    import numpy as np

    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def _iou(a, b) -> float:
    (ax1, ay1), (ax2, ay2) = a
    (bx1, by1), (bx2, by2) = b
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = ix * iy
    ua = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / ua if ua > 0 else 0.0


@pytest.fixture(scope="module")
def frame():
    assert FIXTURE.is_file(), f"缺少离线素材 {FIXTURE}"
    img = _load(FIXTURE)
    assert img is not None
    return img


def test_templates_exist():
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    names = [p.name for p in ET.template_paths()]
    assert names, "没有事件模板素材（assets/.../event_4k_*.png）"


def test_template_hits_event(frame):
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    boxes = ET.find_event_boxes(frame)
    assert boxes, "模板在真实界面上没有命中事件"
    (x1, y1), (x2, y2) = boxes[0]
    w, h = x2 - x1, y2 - y1
    assert 120 <= w <= 700, f"模板框宽度不合理：{w:.0f}"
    assert 150 <= h <= 950, f"模板框高度不合理：{h:.0f}"


def test_template_agrees_with_title_plate(frame):
    """模板框的水平中心必须和**标题牌 x** 对得上（标题牌是独立信号，逐帧稳定）。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    titles = R._find_event_titles(bgr=frame)
    if not titles:
        pytest.skip("该帧标题牌未出现（会淡出）")
    tpl = ET.find_event_boxes(frame)
    assert tpl
    tx = titles[0][0]
    cx = (tpl[0][0][0] + tpl[0][1][0]) / 2.0
    assert abs(cx - tx) <= 160, f"模板中心 {cx:.0f} 与标题牌 x={tx:.0f} 相差 {abs(cx-tx):.0f}px"


def test_merge_dedupes(frame):
    """合并（YOLO + 模板）后不应出现两个几乎重合的框。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    merged = R._interact_candidates(None, use_templates=True, bgr=frame) or []
    for i in range(len(merged)):
        for j in range(i + 1, len(merged)):
            assert _iou(merged[i], merged[j]) <= 0.75, "合并后仍有重复框（去重失效）"


def test_merge_keeps_template_box(frame):
    """合并必须**保住模板那个框**（不能被 YOLO 的错框挤掉）。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    tpl = ET.find_event_boxes(frame)
    assert tpl
    merged = R._interact_candidates(None, use_templates=True, bgr=frame) or []
    assert any(_iou(tpl[0], b) >= 0.5 for b in merged), "合并后模板框丢了"


# --------------------------------------------------------------------------- 外壳几何
def _fixture(name: str):
    import cv2
    import numpy as np

    from tests_support import FIXTURES  # noqa: F401  (占位，实际下面直接算路径)

    p = FIXTURES / name
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


def test_shell_finds_event_without_using_painting():
    """外壳几何（只看紫色边框形状，不看画心）必须命中事件、且落在事件框附近。"""
    from pathlib import Path

    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import event_templates as ET

    fx = Path(__file__).resolve().parent / "fixtures" / "ui" / "in_run__事件在正面_标题牌1.png"
    img = cv2.imdecode(np.fromfile(str(fx), dtype=np.uint8), cv2.IMREAD_COLOR)
    shells = ET.shell_boxes(img)
    assert shells, "外壳检测没找到事件（紫色边框 + 四边形）"
    (x1, y1), (x2, y2) = shells[0]
    assert 200 < x1 < 400 and 200 < y1 < 320, f"外壳位置异常：{shells[0]}"
    assert 0.55 <= (x2 - x1) / (y2 - y1) <= 0.95, "宽高比不在事件画框范围"
    score = ET.confirm_by_shell_template(img, shells[0])
    assert score >= 0.45, f"框套模板复核分过低：{score:.3f}"


def test_shell_no_false_positive_on_other_ui():
    """暂停面板 / 差分宇宙主页 不该冒出"事件外壳"（防误报）。"""
    from pathlib import Path

    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import event_templates as ET

    base = Path(__file__).resolve().parent / "fixtures" / "ui"
    for name in ("pause__暂停面板.png", "du_home__乐园漫记.png"):
        img = cv2.imdecode(np.fromfile(str(base / name), dtype=np.uint8), cv2.IMREAD_COLOR)
        assert ET.shell_boxes(img) == [], f"{name} 上误检出了事件外壳"
        assert ET.find_event_boxes(img) == [], f"{name} 上合并入口误检"
