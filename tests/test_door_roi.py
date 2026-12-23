# -*- coding: utf-8 -*-
"""优化 #1-C（2026-12-23）：找门眼睛模板的**保守 ROI**（作者：「一开始先保守一点，我担心 ROI 太小学别不到」）。

做法：上一步刚见过睁眼门（`_DOOR_SEEN_OPEN` 记了门框、≤2 步、同区域）⇒ 本步只在上一步门框扩出的
保守窗口里跑 `_find_eyes_by_template(roi=...)`（尺度仍按全帧宽、坐标仍按全帧）；
**ROI 没命中 ⇒ `_find_door_by_eyes` 立刻回退整帧重扫**（结果不降级，只多花一次 ROI 扫描）。
窗口下限：60% 帧宽 × 70% 帧高；框外各扩 max(15% 帧宽, 0.5×框宽) / max(15% 帧高, 0.4×框高)。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))
_DATA = _ROOT / "tests" / "data"
_STAGE = "（5/13）第二位面-战斗"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _img(name):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    p = _DATA / name
    assert p.is_file(), f"缺 fixture：{p}"
    img = cv2.imdecode(np.fromfile(str(p), dtype="uint8"), cv2.IMREAD_COLOR)
    assert img is not None
    return img


def test_roi_from_box_conservative():
    R = _R()
    fw, fh = 3840, 2160
    box = ((1600, 700), (1850, 1150))          # 小远门（框 250×450，居中）
    roi = R._door_roi_from_box(box, fw, fh)
    assert roi is not None
    x1, y1, x2, y2 = roi
    assert 0 <= x1 < x2 <= fw and 0 <= y1 < y2 <= fh
    assert x1 <= box[0][0] and y1 <= box[0][1] and x2 >= box[1][0] and y2 >= box[1][1]
    assert (x2 - x1) >= R.DOOR_ROI_MIN_W_RATIO * fw - 1
    assert (y2 - y1) >= R.DOOR_ROI_MIN_H_RATIO * fh - 1
    # 保守：窗口明显小于整帧（否则没省）
    assert (x2 - x1) * (y2 - y1) < 0.85 * fw * fh
    assert R._door_roi_from_box(None, fw, fh) is None
    assert R._door_roi_from_box(((5, 5), (5, 5)), fw, fh) is None


def test_roi_hint_gating(monkeypatch):
    R = _R()
    np = pytest.importorskip("numpy")

    monkeypatch.setattr(R, "_frame_grab", lambda: np.zeros((2160, 3840, 3), dtype=np.uint8), raising=False)
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    monkeypatch.setattr(R, "_DOOR_SEEN_OPEN", {"seq": 10, "area": "5/13|战斗",
                                                "box": ((1600, 700), (1850, 1150))}, raising=False)
    roi = R._door_roi_hint(_STAGE)
    assert roi is not None and len(roi) == 4
    # 超出步数预算 ⇒ 不用 ROI（回到旧行为）
    monkeypatch.setattr(R, "_FLOW_SEQ", 10 + R._DOOR_SEEN_OPEN_HOLD + 1, raising=False)
    assert R._door_roi_hint(_STAGE) is None
    # 换了区域 ⇒ 不用 ROI
    monkeypatch.setattr(R, "_FLOW_SEQ", 10, raising=False)
    assert R._door_roi_hint("（5/13）第二位面-商店") is None
    # 没记过框（旧状态）⇒ None
    monkeypatch.setattr(R, "_DOOR_SEEN_OPEN", {"seq": 10, "area": "5/13|战斗"}, raising=False)
    assert R._door_roi_hint(_STAGE) is None


def test_eyes_template_roi_same_box_as_full():
    """真帧：ROI 命中时框应与整帧扫描一致；ROI 不含门 ⇒ None（交给整帧回退）。"""
    R = _R()
    for name in ("door_open_mid_4k.jpg", "door_open_near_4k.jpg", "door_open_midnear_4k.jpg"):
        img = _img(name)
        box_full, ed, sc = R._find_eyes_by_template(bgr=img)
        assert box_full is not None, f"{name}: 整帧应命中"
        roi = R._door_roi_from_box(box_full, img.shape[1], img.shape[0])
        box_roi, ed2, sc2 = R._find_eyes_by_template(bgr=img, roi=roi)
        assert box_roi == box_full, f"{name}: ROI 结果应与整帧一致 {box_roi} vs {box_full}"
        assert abs(sc2 - sc) < 1e-6
        # 给一个不含门的 ROI（左上角一小块）⇒ 没命中
        box_none, _ed3, _sc3 = R._find_eyes_by_template(bgr=img, roi=(0, 0, 300, 200))
        assert box_none is None, f"{name}: 不含门的 ROI 不该命中"


def test_find_door_by_eyes_roi_fallback(monkeypatch):
    """ROI 没命中 ⇒ 整帧回退，结果不降级，并记一次 miss。"""
    R = _R()
    img = _img("door_open_mid_4k.jpg")
    seen = []
    monkeypatch.setattr(R, "_note_door_roi", lambda hit: seen.append(bool(hit)), raising=False)
    full = R._find_door_by_eyes(bgr=img)
    assert full is not None
    got = R._find_door_by_eyes(bgr=img, roi=(0, 0, 300, 200))
    assert got == full, "ROI 未命中必须回退整帧，返回同样的框"
    assert seen and seen[-1] is False, "回退要记 miss"
    roi = R._door_roi_from_box(full, img.shape[1], img.shape[0])
    seen.clear()
    got2 = R._find_door_by_eyes(bgr=img, roi=roi)
    assert got2 == full
    assert seen and seen[-1] is True, "ROI 命中记 hit"


def test_flow_wires_roi_conservatively():
    """源码守卫：flow 把 ROI 传给门态判定；只在记过「睁眼门框」时由 `_door_roi_hint` 给出。"""
    import inspect

    R = _R()
    src = inspect.getsource(R._flow_step_once_raw)
    assert "roi=_door_roi_hint(stage_text)" in src
    assert "box=_door_box" in src
    # ROI 只是提示：`_find_door_by_eyes` 里必须有整帧回退
    src2 = inspect.getsource(R._find_door_by_eyes)
    assert "if roi is not None:" in src2 and "_note_door_roi(False)" in src2
