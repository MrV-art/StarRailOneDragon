# -*- coding: utf-8 -*-
"""选择页「点卡没选中」闭环 + 选中判据的真值（run55 实机诊断后 2026-12-22 重标定）。

背景（run55 18:20–18:34）：闭环用「青色边框=选中」判据；卡 1 自带青色 ⇒ 以为已选中 ⇒
    点卡 0 次 ⇒ 实际没选中（确认按钮灰）⇒ 确认怎么点都无效 ⇒ BLOCKED ×8 ⇒ 卡 13 分钟。
    实机诊断（同一页、我们两次点击**前后**的两帧，见 tests/data 里的 1850/1851）证明：
      · 青色边框**不是**选中：点第 2 张后第 1 张的青色**仍在**；
      · 真正选中 = **白色亮边框** + 「确认」按钮变亮（独立通道：按钮 V ≈43 → ≈164）。
    现在：`choice.selected_card_index()` 用**白边**判「选中了没」；
    「惊世奇迹/愿力满盈」页三张卡自带白边（0.12~0.18）⇒ `choice.white_frame_page()` False，
    闭环退回「只点一次卡就确认」，不空转重点。
真值纪律：正负样本必须同页、来自同一次点击前后；且必须有一个**与判据无关**的通道
    （确认按钮亮度 / 界面是否离开 choice）对同一帧说同一件事 —— 不许自己给自己定标签。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

#: 点击**前**：第 1 张青色边框、无白框、确认按钮灰（V≈43）
BEFORE = _HERE / "data" / "20261222-1850_choice_bless_cyan_unselected.png"
#: 点第 2 张**后**：第 2 张白色亮框（白边 0.25）、确认按钮亮白（V≈164）、第 1 张青色仍在
AFTER = _HERE / "data" / "20261222-1851_choice_bless_selected.png"
#: 4K 未选中帧（run55 18:20:38，青色在第 1 张、白边 0.00）
UNSELECTED_4K = _HERE / "data" / "20261222-182038_choice_bless_cyan_unselected_4k.jpg"
#: 曾被误标成「选中」的 4K 帧（2026-12-10）：青色 0.53，但确认按钮 V≈42 ⇒ 其实没选中
MISLABELED_1210 = _HERE / "data" / "20261210-150926_choice_bless.jpg"
#: 惊世奇迹 4K 帧：三张卡自带白边（0.12~0.18）⇒ 白框判据不适用
MIRACLE_4K = _HERE / "data" / "20261209-111528_choice.jpg"
MIRACLE_4K_B = _HERE / "data" / "20261209-090401_choice2.jpg"


def _cv2():
    return pytest.importorskip("cv2")


def _load(path):
    cv2 = _cv2()
    img = cv2.imread(str(path))
    assert img is not None, f"读不到帧 {path}"
    return img


def _confirm_v(img) -> float:
    """独立通道：「确认」按钮区域的平均亮度（灰度口径 V）。灰/禁用 ≈42，亮白/可点 ≈164。"""
    cv2 = _cv2()
    h, w = img.shape[:2]
    crop = img[int(0.86 * h):int(0.935 * h), int(0.80 * w):int(0.965 * w)]
    return float(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[..., 2].mean())


def test_selected_criterion_matches_independent_channel():
    """白框判据必须和**另一路**（确认按钮亮灭）说同一件事：前=没选中、后=选中第 2 张。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    before, after = _load(BEFORE), _load(AFTER)

    # 独立通道：确认按钮亮度（不是判据自己算的）
    assert _confirm_v(before) < 80, f"点卡前确认按钮应禁用/灰（V={_confirm_v(before):.0f}）"
    assert _confirm_v(after) > 120, f"点卡后确认按钮应亮白（V={_confirm_v(after):.0f}）"

    # 判据：前=没选中（青色不算）；后=第 2 张（下标 1）
    assert CH.selected_card_index(before) is None, "点卡前（只有青色）不是选中"
    assert CH.white_frame_page(before) is True, "点卡前这页仍是白框型（读得出没选中）"
    assert CH.selected_card_index(after) == 1, "点第 2 张后应判出下标 1"
    assert CH.white_frame_page(after) is True

    ratios = [CH.selected_border_ratio(after, r) for r in CH.card_rects(after)]
    assert ratios[1] >= 2.0 * CH.SELECT_WHITE_MIN, f"正样本白边余量不足：{ratios}"
    assert max(ratios[0], ratios[2]) < CH.SELECT_WHITE_MIN, f"非选中卡不该过线：{ratios}"
    rb = [CH.selected_border_ratio(before, r) for r in CH.card_rects(before)]
    assert max(rb) < CH.SELECT_WHITE_MIN, f"青色帧的白边不该过线：{rb}"


def test_old_cyan_calibration_frame_is_not_selected():
    """旧标定帧（青色 0.53）其实是**没选中**：判据必须说 None，独立通道（按钮灰）同结论。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    img = _load(MISLABELED_1210)
    assert _confirm_v(img) < 80, "12-10 帧确定按钮是灰的（未选中）"
    assert CH.selected_card_index(img) is None, "青色边框不能当选中判据"
    assert CH.white_frame_page(img) is True


def test_4k_unselected_frame_none():
    """4K 的青色未选中帧同样判 None（噪声/尺寸不影响）。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    img = _load(UNSELECTED_4K)
    assert CH.selected_card_index(img) is None
    assert CH.white_frame_page(img) is True


def test_miracle_page_is_unreadable_not_selected():
    """惊世奇迹页三张卡自带白边 ⇒ 判不出选中（返回 None）且 white_frame_page=False（不适用）。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    for f in (MIRACLE_4K, MIRACLE_4K_B):
        img = _load(f)
        assert CH.white_frame_page(img) is False, f"{f.name} 应判为「白框判据不适用」"
        assert CH.selected_card_index(img) is None, f"{f.name} 不该判出某张是选中"


def test_criterion_is_scale_robust():
    """判据按卡宽比例取边条：1600×900 帧放大到 4K 后结论不变（正=下标 1、负=None）。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_port import choice as CH

    for path, want in ((BEFORE, None), (AFTER, 1)):
        img = cv2.resize(_load(path), (3840, 2160))
        assert CH.selected_card_index(img) == want, f"{path.name} 放大到 4K 后结论变了"


def _setup_pick(monkeypatch, frames, target=1, state="in_run"):
    """把 pick_choice 的 IO 换成脚本给的帧序列；返回 (ui_flow, 点击记录)。"""
    cv2 = _cv2()
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow

    imgs = [cv2.imread(str(f)) for f in frames]
    assert all(i is not None for i in imgs)
    seq = iter(imgs)

    def _shot():
        try:
            return next(seq)
        except StopIteration:
            return imgs[-1]

    clicks = []
    monkeypatch.setattr(DU, "screenshot", _shot)
    monkeypatch.setattr(DU, "click_phys", lambda x, y, **k: clicks.append((int(x), int(y))))
    monkeypatch.setattr(CH, "pick_card", lambda f: (target, {"rule": "test"}))
    monkeypatch.setattr(CH, "selected_index", lambda f: None)   # 旧亮度判据：只记日志
    monkeypatch.setattr(ui_flow, "_click_button_text", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow, "detect_state", lambda: state)
    monkeypatch.setattr(ui_flow.time, "sleep", lambda *_: None)
    return ui_flow, clicks


def test_closed_loop_reclicks_when_first_click_lost(monkeypatch):
    """点卡一次没选中（点丢了）⇒ 重抓帧白框=无 ⇒ 再点一次 → 白框落在目标卡才去点确认。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [BEFORE, BEFORE, BEFORE, AFTER], target=1)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 2, f"点丢后应补点一次（实际点卡 {len(clicks)} 次）"


def test_closed_loop_single_click_ok(monkeypatch):
    """一次点中就只点一次（不瞎连点，否则可能把选中点没）。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [BEFORE, BEFORE, AFTER], target=1)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1, f"一次点中就停手（实际点卡 {len(clicks)} 次）"


def test_closed_loop_already_selected_needs_no_click(monkeypatch):
    """进 pick_choice 时白框已在目标卡上（上轮残留）⇒ 不再点卡，直接确认。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [AFTER, AFTER], target=1)
    assert ui_flow._act(("pick_choice",)) is True
    assert clicks == [], f"已选中就不该再点卡（实际 {clicks}）"


def test_closed_loop_unreadable_page_click_once(monkeypatch):
    """判不出选中的页（惊世奇迹）⇒ 只点一次卡就确认（不空转重点 3 次）。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [MIRACLE_4K, MIRACLE_4K], target=0)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1, f"读不出白框的页只点一次（实际 {len(clicks)} 次）"


def test_never_leaving_choice_still_blocks(monkeypatch):
    """确认后一直还在 choice ⇒ 仍报 BLOCKED（不谎报成功）—— 闭环不许改变成功判据。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [BEFORE, BEFORE, AFTER], target=1, state="choice")
    assert ui_flow._act(("pick_choice",)) is False
    assert len(clicks) == 1


def test_source_verification_still_semantic():
    """源码守卫：成功判定仍是「界面是否离开 choice」；闭环只用于决定要不要再点卡。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    start = src.index('if kind == "pick_choice":')
    end = src.index('if kind == "pick_station":')
    block = src[start:end]
    assert "selected_card_index" in block, "闭环必须用标定过的选中判据"
    assert "white_frame_page" in block, "必须区分「读不出白框的页」（惊世奇迹）"
    assert "def _click_card_closed" in block
    assert block.count("_click_card_closed(") >= 3, "第 0 步与第 3 次重试都要走闭环点卡"
    assert "BLOCKED_NO_SELECTION" in block


def test_no_cyan_criterion_left():
    """回归守卫：旧「青色=选中」判据（SELECT_BORDER_*）不许再出现在 choice.py。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/choice.py").read_text(encoding="utf-8")
    assert "SELECT_BORDER_H" not in src and "SELECT_BORDER_MIN" not in src, "青色选中判据应已删除"
    assert "white_frame_page" in src
