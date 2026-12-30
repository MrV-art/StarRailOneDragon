# -*- coding: utf-8 -*-
"""选择页「确认后换了新页」判据（2026-12-23 run59 实机，作者裁决 A）。

现象（run58 10:47/10:52/10:59、11:03，run59 12:03–12:06）：日志「确认后仍在 choice ⇒ 再点一次」
「两次确认都无效 ⇒ 重卡」「BLOCKED_NO_SELECTION」，像是「确认」点击无效 / 选卡没选中。
高频帧（choice_diag/run59）证明**确认生效了**：点卡后有白框 + 确认按钮 V≈227（亮白）；
点确认后屏幕黑一下（转场），12:03:47 出现**新的一张「选择祝福」页**
（说明文案变成「由于技能树额外祝福的效果，可额外选择1次祝福」），再确认又出「你战胜了普通敌人…」新页。
标题一样 ⇒ `_screen_kind` 仍 choice_page ⇒ 旧成功判据「界面有没有离开 choice」把成功当失败。

修（A）：确认后仍在 choice 时先比**页面身份**（整屏 OCR 文本集合的 Jaccard，`ui_flow._same_choice_page`）：
  换了页 ⇒ 上一页确认生效 → 对**新页**重新选卡→确认（最多 CHOICE_MAX_PAGES 页，防空转）；
  同一页 ⇒ 才按旧的「再点确认 / 重卡」重试；三路都无效 ⇒ 仍报 BLOCKED（不谎报成功）。
标定数据：`tests/data/20261223_choice_page_ocr_texts.json`（run58/run59 真帧的 OCR 文本集合）：
  同一页 Jaccard=1.00；不同页 0.10~0.64 ⇒ 阈值 0.75 落在空档。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

TEXTS_JSON = _HERE / "data" / "20261223_choice_page_ocr_texts.json"
BEFORE = _HERE / "data" / "20261222-1850_choice_bless_cyan_unselected.png"
AFTER = _HERE / "data" / "20261222-1851_choice_bless_selected.png"
PAGE_B = _HERE / "data" / "20261223-120347_choice_extra_bless_page.jpg"


def _texts() -> dict:
    return json.loads(TEXTS_JSON.read_text(encoding="utf-8"))


def _jac(a: set, b: set) -> float:
    u = len(a | b)
    return (len(a & b) / u) if u else 1.0


def test_same_page_sets_from_real_frames():
    """真实帧的 OCR 文本集合：同一页 1.00（>阈值）；不同页 ≤0.64（<阈值）。"""
    from sr_od.app.div_uni.m7a_port import ui_flow

    T = _texts()
    same = [("r58_0079", "r58_0024")]                 # run58 10:53:35 vs 10:53:41：同一张（青枝朱弦…）
    for a, b in same:
        assert _jac(set(T[a]), set(T[b])) >= 0.99, f"{a}/{b} 同一页应≈1.0"
        assert ui_flow._same_choice_page(frozenset(T[a]), frozenset(T[b])) is True

    diff = [
        ("r58_0008", "r58_0078"),                     # 两个不同的祝福页（端惑棒… vs 顺序写入的轨道…）
        ("r58_0078", "r58_0079"),                     # 顺序写入的轨道… vs 青枝朱弦…（= run58 确认后的新页）
        ("20261223-120333_choice_bless_4k_whiteborder.jpg",
         "20261223-120347_choice_extra_bless_page.jpg"),   # run59：祝福页 → 额外祝福页
        ("20261223-120347_choice_extra_bless_page.jpg",
         "20261223-120441_choice_bless_page_c.jpg"),       # 额外祝福页 → 再一张祝福页
    ]
    for a, b in diff:
        assert _jac(set(T[a]), set(T[b])) < 0.70, f"{a}/{b} 不同页 Jaccard 应明显低于阈值"
        assert ui_flow._same_choice_page(frozenset(T[a]), frozenset(T[b])) is False, f"{a}/{b} 应判为换页"


def test_same_choice_page_empty_is_conservative():
    """OCR 读不出（空集）⇒ 保守当同一页（走旧重试，不误报成功）。"""
    from sr_od.app.div_uni.m7a_port import ui_flow

    assert ui_flow._same_choice_page(frozenset(), frozenset({"a"})) is True
    assert ui_flow._same_choice_page(frozenset({"a"}), frozenset()) is True
    assert ui_flow._same_choice_page(frozenset(), frozenset()) is True


def _setup_multi(monkeypatch):
    """两页（祝福页 → 额外祝福页）模拟：返回 (ui_flow, clicks, state)。"""
    import cv2

    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow

    T = _texts()
    imgs = [cv2.imread(str(p)) for p in (BEFORE, BEFORE, AFTER, PAGE_B, PAGE_B, PAGE_B, AFTER)]
    assert all(i is not None for i in imgs)
    sig_a = frozenset(T["20261223-120333_choice_bless_4k_whiteborder.jpg"])
    sig_b = frozenset(T["20261223-120347_choice_extra_bless_page.jpg"])
    idx_of = {id(imgs[0]): sig_a, id(imgs[1]): sig_a, id(imgs[2]): sig_a,
              id(imgs[3]): sig_b, id(imgs[4]): sig_b, id(imgs[5]): sig_b, id(imgs[6]): sig_a}
    seq = iter(imgs)

    def _shot():
        try:
            return next(seq)
        except StopIteration:
            return imgs[-1]

    clicks = []
    monkeypatch.setattr(DU, "screenshot", _shot)
    monkeypatch.setattr(DU, "click_phys", lambda x, y, **k: clicks.append((int(x), int(y))))
    monkeypatch.setattr(CH, "pick_card", lambda f: (1, {"rule": "test"}))
    monkeypatch.setattr(CH, "selected_index", lambda f: None)
    monkeypatch.setattr(ui_flow, "_click_button_text", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow, "time", type("T", (), {"sleep": staticmethod(lambda *_: None)}))
    monkeypatch.setattr(ui_flow, "_choice_page_sig", lambda f: idx_of.get(id(f), frozenset()))

    st = {"n": 0}

    def _state():
        # ★ 2026-12-30（优化 10）：`_left_choice` 轮询步长 0.8 → 0.5s ⇒ 4.0s 预算内 detect_state 从 5 次变 8 次
        st["n"] += 1
        return "choice" if st["n"] <= 8 else "in_run"

    monkeypatch.setattr(ui_flow, "detect_state", _state)
    monkeypatch.setattr(ui_flow, "_fail_snap", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(ui_flow, "_next_state_fail", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(ui_flow, "_obs_invalidate", lambda *a, **k: None, raising=False)
    return ui_flow, clicks, st


def test_confirm_then_new_page_picks_new_page_and_succeeds(monkeypatch):
    """确认后出现**新选择页**（仍是 choice）⇒ 判上一页确认生效 → 对新页重新选卡→确认 → 离开后 True。

    旧代码在这一步会把新页当成「确认无效」→ 再点确认（新页没选卡，灰）→ 重卡 → BLOCKED。
    """
    ui_flow, clicks, st = _setup_multi(monkeypatch)
    assert ui_flow._act(("pick_choice",)) is True
    assert len(clicks) == 2, f"两页各点卡一次（实际 {len(clicks)}：{clicks}）"
    # 第 1 页：确认后 detect_state 轮询 8 次（0.5s×8=4s 预算）都是 choice（连续取到同一状态）→ 判换页 →
    # 第 2 页确认后第 9 次 detect_state 已是 in_run ⇒ 成功。
    assert st["n"] == 9, f"确认后仍在 choice 时先判换页、再对新页再确认（detect_state 调了 {st['n']} 次）"


def test_source_guard_uses_page_identity():
    """源码守卫：pick_choice 的「仍在 choice」分支必须先比页面身份，再走旧重试；换页不算失败。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    start = src.index('if kind == "pick_choice":')
    end = src.index('if kind == "pick_station":')
    block = src[start:end]
    assert "_same_choice_page(" in block, "确认后仍在 choice 必须先比页面身份（换页=成功）"
    assert block.count("_same_choice_page(") >= 3, "三次确认路径都要有换页判定"
    assert "continue" in block, "换页后要回到循环顶对新页重新选卡"
    assert "CHOICE_MAX_PAGES" in block, "换页循环必须有上限（防空转）"
    assert "BLOCKED_NO_SELECTION" in block, "同一页三路重试都无效仍要报 BLOCKED（不谎报成功）"
    assert "def _choice_page_sig" in src and "def _same_choice_page" in src
