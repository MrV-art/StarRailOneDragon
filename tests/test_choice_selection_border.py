# -*- coding: utf-8 -*-
"""选择页「点卡没选中」的闭环（run53/run54 实机后，作者 2026-12-22 裁决 A）。

事实（run53 11:53–11:55 / run54 13:08、13:13、13:16、13:20、13:37、13:47、13:53）：
    选择祝福/请选择方程 的「点卡一次」偶尔没选中（确认按灰的、按不动），
    后续「再点确认 → 点两次卡」也救不回来 ⇒ 三条路径全败 BLOCKED_NO_SELECTION，
    每处白耗 1~2.5 分钟（run54 共约 9 分钟）。
    选中卡的卡框是一圈**青色亮边**（不是亮度）：4K 帧量过 —— 选中 0.39~0.53 / 未选中 0.00~0.05
    （亮边判据在「惊世奇迹」屏会三张都 0.75 误报，所以不能用亮度，只用青色）。
现在：`choice.selected_card_index()` 用青色边框判「选中了没」；
    `ui_flow.pick_choice` 点卡后重抓帧验选中 → 没选中再点（最多 3 次）→ 才点确认。
    最终成功与否仍只看界面是否离开 choice（语义验证）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

#: 未选中帧（4K 真帧，青色边框占比 0.00）
UNSELECTED = _HERE / "data" / "20261209-111528_choice.jpg"
#: 选中第 0 张的帧（4K 真帧，青色边框占比 0.53）
SELECTED_0 = _HERE / "data" / "20261210-150926_choice_bless.jpg"


def _cv2():
    return pytest.importorskip("cv2")


def _load(path):
    cv2 = _cv2()
    img = cv2.imread(str(path))
    assert img is not None, f"读不到帧 {path}"
    return img


def test_selected_card_index_calibrated_on_real_frames():
    """青色边框判据：正样本（选中的帧）判出下标；负样本全 None，且阈值留足余量。"""
    cv2 = pytest.importorskip("cv2")  # noqa: F841
    from sr_od.app.div_uni.m7a_port import choice as CH

    assert UNSELECTED.is_file() and SELECTED_0.is_file(), "缺 tests/data 里的选择页帧"

    pos = _load(SELECTED_0)
    assert CH.selected_card_index(pos) == 0, "选中第 1 张的真帧应判出 0"
    ratios = [CH.selected_border_ratio(pos, r) for r in CH.card_rects(pos)]
    assert ratios[0] >= 2.0 * CH.SELECT_BORDER_MIN, f"正样本余量不足：{ratios}"
    assert max(ratios[1:]) < CH.SELECT_BORDER_MIN, f"未选中卡不该过线：{ratios}"

    # 负样本：未选中屏 / 旧误报帧 / 单卡页
    for name in ("20261209-111528_choice.jpg", "20261209-090401_choice2.jpg",
                 "choice_selected_4k.png", "choice_single_card_4k.jpg"):
        f = _HERE / "data" / name
        if not f.is_file():
            continue
        img = _load(f)
        assert CH.selected_card_index(img) is None, f"{name} 不该判出选中卡"
        assert max(CH.selected_border_ratio(img, r) for r in CH.card_rects(img)) < CH.SELECT_BORDER_MIN, (
            f"{name} 青色边框占比不该过线")


def _setup_pick(monkeypatch, frames, state="in_run"):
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
    monkeypatch.setattr(CH, "pick_card", lambda f: (0, {"rule": "test"}))
    monkeypatch.setattr(CH, "card_point", lambda f, i: (964, 839))
    monkeypatch.setattr(CH, "selected_index", lambda f: None)   # 旧亮度判据：只记日志
    monkeypatch.setattr(ui_flow, "_click_button_text", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow, "detect_state", lambda: state)
    monkeypatch.setattr(ui_flow.time, "sleep", lambda *_: None)
    return ui_flow, clicks


def test_closed_loop_reclicks_when_first_click_lost(monkeypatch):
    """点卡一次没选中（点丢了）⇒ 看选中边框=无 ⇒ 再点一次 → 选中了才去点确认。"""
    ui_flow, clicks = _setup_pick(
        monkeypatch, [UNSELECTED, UNSELECTED, UNSELECTED, SELECTED_0])   # 第 1 下丢了
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 2, f"点丢后应补点一次（实际点卡 {len(clicks)} 次）"


def test_closed_loop_single_click_ok(monkeypatch):
    """一次点中就只点一次（不瞎连点，否则可能把选中点没）。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [UNSELECTED, UNSELECTED, SELECTED_0])
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 1, f"一次点中就停手（实际点卡 {len(clicks)} 次）"


def test_closed_loop_already_selected_needs_no_click(monkeypatch):
    """进 pick_choice 时卡已选中（上轮残留）⇒ 不再点卡，直接确认。"""
    ui_flow, clicks = _setup_pick(monkeypatch, [SELECTED_0, SELECTED_0])
    assert ui_flow._act(("pick_choice",)) is True
    assert clicks == [], f"已选中就不该再点卡（实际 {clicks}）"


def test_closed_loop_blind_screen_bounded_clicks(monkeypatch):
    """判据看不到的屏（一直 None）⇒ 最多点 3 次（奇数=仍落在选中态）就不再点。"""
    ui_flow, clicks = _setup_pick(
        monkeypatch, [UNSELECTED, UNSELECTED, UNSELECTED, UNSELECTED, UNSELECTED])
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 3, f"盲屏最多点 3 次（实际 {len(clicks)} 次）"


def test_never_leaving_choice_still_blocks(monkeypatch):
    """确认后一直还在 choice ⇒ 仍报 BLOCKED（不谎报成功）—— 闭环不许改变成功判据。"""
    ui_flow, clicks = _setup_pick(
        monkeypatch, [UNSELECTED, UNSELECTED, SELECTED_0, SELECTED_0], state="choice")
    assert ui_flow._act(("pick_choice",)) is False
    assert len(clicks) == 1


def test_source_verification_still_semantic():
    """源码守卫：成功判定仍是「界面是否离开 choice」；闭环只用于决定要不要再点卡。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    start = src.index('if kind == "pick_choice":')
    end = src.index('if kind == "pick_station":')
    block = src[start:end]
    assert "selected_card_index" in block, "闭环必须用标定的选中边框判据"
    assert "def _click_card_closed" in block
    assert block.count("_click_card_closed(") >= 3, "第 0 步与第 3 次重试都要走闭环点卡"
    assert "BLOCKED_NO_SELECTION" in block
