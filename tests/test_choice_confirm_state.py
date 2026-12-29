# -*- coding: utf-8 -*-
r"""确认键两态判据（「确认键亮不亮」= 有没有选中）—— 2026-12-29 作者：
「那不同的界面的确认键的素材是不是也要采集一下，然后适配进不同界面的状态机」。

素材：`tests/data/choice_confirm/`（8 张确认键裁片，来自 2026-12-29 实机 4K 帧）：
  · 白框族（选择祝福 / 选择奇物）：未选中=灰 0.02 ｜ 选中=亮白 0.75~0.94
  · 黄绿族（愿力满盈·选择你的奇迹 / 选择惊世奇迹）：未选中=灰棕 0.10 ｜ 选中=黄绿 0.93~0.98
判据 `choice.confirm_enabled_roi / confirm_enabled_at`：ROI 里亮像素(V>150)占比 ≥ 0.5 ⇔ 可用（选中）。

用途：惊世奇迹/愿力满盈 页白框判据读不出 ⇒ 之前「只点一次卡」不验选中 ⇒ 18:09 点空了还去点灰的确认；
现在 `ui_flow._click_card_closed` 的读不出分支改成「点卡 → 看确认键亮不亮 → 仍禁用就再点（≤3 次）」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

D = Path(__file__).resolve().parent / "data"
CC = D / "choice_confirm"

#: 确认键裁片 → 期望（True=可用/已选中；False=禁用/未选中）
CASES = {
    "bless_off.png": False,
    "bless_on.png": True,
    "bless_on_cyan.png": True,
    "curio_off.png": False,
    "curio_on.png": True,
    "miracle_on.png": True,
    "jinji_off.png": False,
    "jinji_on.png": True,
}

#: 4K 整帧用 `confirm_point` 当「确认」中心 —— 已选中的帧应为 True，未选中的应为 False
FRAMES_4K = {
    "20261223-120333_choice_bless_4k_whiteborder.jpg": True,
    "20261222-182038_choice_bless_cyan_unselected_4k.jpg": False,
    "20261223-120109_choice_equation_4k_whiteborder.jpg": True,
    "20261210-150926_choice_bless.jpg": False,
}


def _cv2():
    import pytest
    return pytest.importorskip("cv2")


def test_confirm_roi_cases():
    """8 张确认键裁片：两族（白框/黄绿）× 两态（未选中/选中）全部判对。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_port import choice as CH

    for name, want in CASES.items():
        img = cv2.imread(str(CC / name))
        assert img is not None, f"素材缺失：{name}"
        got = CH.confirm_enabled_roi(img)
        assert got is want, f"{name}: got {got} want {want}"


def test_confirm_enabled_at_4k_frames():
    """4K 整帧：按 confirm_point 抠 ROI → 选中帧 True / 未选中帧 False。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_port import choice as CH

    for name, want in FRAMES_4K.items():
        img = cv2.imread(str(D / name))
        if img is None:
            import pytest
            pytest.skip(f"帧不存在：{name}")
        cx, cy = CH.confirm_point(img)
        got = CH.confirm_enabled_at(img, cx, cy)
        assert got is want, f"{name}: got {got} want {want}"


def test_confirm_enabled_roi_empty():
    from sr_od.app.div_uni.m7a_port import choice as CH

    assert CH.confirm_enabled_roi(None) is None
    assert CH.confirm_enabled_roi(np.zeros((0, 0, 3), dtype=np.uint8)) is None
    assert CH.confirm_enabled_at(None, 10, 10) is None


def _setup_miracle(monkeypatch, confirm_seq):
    """惊世奇迹页（白框读不出）的 pick_choice 环境：_confirm_button_state 按 confirm_seq 依次返回。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH, ui_flow

    img = cv2.imread(str(D / "20261209-111528_choice.jpg"))
    assert img is not None
    clicks = []
    monkeypatch.setattr(DU, "screenshot", lambda: img)
    monkeypatch.setattr(DU, "click_phys", lambda x, y, **k: clicks.append((int(x), int(y))))
    monkeypatch.setattr(CH, "pick_card", lambda f: (1, {"rule": "test"}))
    monkeypatch.setattr(CH, "selected_index", lambda f: None)
    monkeypatch.setattr(ui_flow, "_click_button_text", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    monkeypatch.setattr(ui_flow.time, "sleep", lambda *_: None)
    monkeypatch.setattr(ui_flow, "_choice_page_sig", lambda *a, **k: frozenset({"<stub>"}))
    _seq = list(confirm_seq)

    def _st(*a, **k):
        return _seq.pop(0) if _seq else True

    monkeypatch.setattr(ui_flow, "_confirm_button_state", _st)
    return ui_flow, clicks


def test_unreadable_page_clicks_until_confirm_enabled(monkeypatch):
    """惊世奇迹页（读不出白框）：点卡 → 确认键仍禁用（False）→ **再点一次** → 确认键亮（True）→ 停。"""
    ui_flow, clicks = _setup_miracle(monkeypatch, [False, True])
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 2, f"确认键禁用时应再点卡（实际 {len(clicks)} 次）"


def test_unreadable_page_one_click_when_confirm_enabled(monkeypatch):
    """惊世奇迹页：点一次卡确认键就亮（True）→ 不再多点。"""
    ui_flow, clicks = _setup_miracle(monkeypatch, [True])
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1


def test_unreadable_page_unknown_confirm_keeps_old_once(monkeypatch):
    """确认键读不到（None）⇒ 退回旧行为：只点一次卡。"""
    ui_flow, clicks = _setup_miracle(monkeypatch, [None])
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1


def test_source_confirm_state_used_in_choice():
    """源码守卫：读不出白框的分支必须用 `_confirm_button_state` 验选中（不再点完就走）。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    i = src.index("def _click_card_closed")
    j = src.index("# ── ★ 2026-12-23（run59 实机", i)
    seg = src[i:j]
    assert "_confirm_button_state()" in seg, "读不出白框的页要看确认键状态"
    assert "confirm" in seg and "st is not False" in seg, "确认键禁用要再点（循环）"
