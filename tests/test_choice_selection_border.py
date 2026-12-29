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
#: ★ 2026-12-23（run59 实拍）：4K「已选中」帧（第 1 张白框 + 确认按钮 V≈162/225 亮白）。
#:   白框比 card_rects 的框内缩 14~21px ⇒ 旧口径（只采外沿 10px 的条）只测到 0.028（<0.12）
#:   ⇒ selected_card_index=None ⇒ 日志「点卡后白框=无⇒再点一次」→ 同一张卡连点 3 次。
WHITEBORDER_4K = _HERE / "data" / "20261223-120333_choice_bless_4k_whiteborder.jpg"
WHITEBORDER_4K_EQ = _HERE / "data" / "20261223-120109_choice_equation_4k_whiteborder.jpg"
#: 新弹出的选择页（未选中：确认按钮 V≈41/42 灰）——「换页」判据的样本（见 test_choice_page_identity.py）
EXTRA_BLESS_PAGE = _HERE / "data" / "20261223-120347_choice_extra_bless_page.jpg"
BLESS_PAGE_C = _HERE / "data" / "20261223-120441_choice_bless_page_c.jpg"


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


def test_4k_selected_frame_detected_after_inset_search():
    """★ 2026-12-23（run59 实拍，作者 B）：4K 已选中帧的白框缩进在 card_rects 框内侧 14~21px。

    旧口径只采「外沿 10px 的条」⇒ 只测到 0.028（<0.12）⇒ 以为没选中、又点卡（同一张卡连点 3 次）。
    修：`selected_border_ratio` 每条边在「外沿→内缩 3.5% 卡宽」的带里逐条找、取最大。
    独立通道（确认按钮亮度）同结论：亮白。
    """
    from sr_od.app.div_uni.m7a_port import choice as CH

    for f in (WHITEBORDER_4K, WHITEBORDER_4K_EQ):
        img = _load(f)
        assert _confirm_v(img) > 120, f"{f.name} 确认按钮应是亮白（独立通道）"
        assert CH.white_frame_page(img) is True, f"{f.name} 应仍是白框型页"
        assert CH.selected_card_index(img) == 0, f"{f.name} 应判出第 1 张选中"
        ratios = [CH.selected_border_ratio(img, r) for r in CH.card_rects(img)]
        assert ratios[0] >= CH.SELECT_WHITE_MIN, f"{f.name} 选中卡白边没过线：{ratios}"
        assert max(ratios[1], ratios[2]) < CH.SELECT_WHITE_MIN, f"{f.name} 非选中卡不该过线：{ratios}"


def test_new_choice_pages_not_selected():
    """确认后新弹出的选择页（run59 额外祝福页 / 再一张祝福页）：没选中 ⇒ None；确认按钮灰。"""
    from sr_od.app.div_uni.m7a_port import choice as CH

    for f in (EXTRA_BLESS_PAGE, BLESS_PAGE_C):
        img = _load(f)
        assert _confirm_v(img) < 80, f"{f.name} 新页未选卡，确认按钮应是灰的"
        assert CH.selected_card_index(img) is None, f"{f.name} 不该判出选中卡"
        assert CH.white_frame_page(img) is True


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
    # ★ 2026-12-23：页面身份占位（恒定 = 同一页）—— 「换页」行为见 test_choice_page_identity.py
    monkeypatch.setattr(ui_flow, "_choice_page_sig", lambda *a, **k: frozenset({"<stub>"}))
    # ★ 2026-12-29：读不出白框的页（惊世奇迹）改用「确认键状态」验选中 —— 这里占位成 None（=读不到，
    #   按旧行为只点一次）；确认键闭环见 tests/test_choice_confirm_state.py
    monkeypatch.setattr(ui_flow, "_confirm_button_state", lambda *a, **k: None)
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


def test_closed_loop_already_selected_still_clicks_once(monkeypatch):
    """★ 2026-12-29（作者：「以后先点一下再点确认呗」）：白框已在目标卡上也**先点一下卡**再确认。

    旧行为（已选中就不点卡 ⇒ 点卡 0 次）在 15:04–15:11 / 17:16–17:22 两次卡死（白框在卡1 + 确认亮、
    确认点不动）；实测点一下卡后确认就过。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [AFTER, AFTER], target=1)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1, f"已选中也要先点一下卡（实际 {clicks}）"


def test_closed_loop_unreadable_page_click_once(monkeypatch):
    """判不出选中的页（惊世奇迹）⇒ 只点一次卡就确认（不空转重点 3 次）。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [MIRACLE_4K, MIRACLE_4K], target=0)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1, f"读不出白框的页只点一次（实际 {len(clicks)} 次）"


def test_never_leaving_choice_still_blocks(monkeypatch):
    """确认后一直还在 choice ⇒ 仍报 BLOCKED（不谎报成功）—— 闭环不许改变成功判据。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [BEFORE, BEFORE, AFTER], target=1, state="choice")
    assert ui_flow._act(("pick_choice",)) is False
    # 第 0 步点 1 次 + 「重卡」那次又点 1 次（★ 2026-12-29：已选中也先点一下）
    assert len(clicks) == 2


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
