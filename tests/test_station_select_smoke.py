# -*- coding: utf-8 -*-
"""`_handle_station_select` 冒烟（打桩，不碰游戏）+ 闸门 ㉚ 名单 M4。

覆盖 4 条分支：
    · 读不到卡名 ⇒ 不盲点
    · 正常路径：选最优卡 → 点「确定」→ 界面消失 + 区域已知 ⇒ True
    · 找不到「确定」⇒ False（说清原因）
    · 选了但区域**不在清单**（冒险之类）⇒ BLOCKED_UNSUPPORTED_AREA（FMEA M3）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _stub_env(monkeypatch, cards, *, click_confirm=True, gone=True, stage_area="战斗"):
    R = _R()
    clicks = []

    rows = [(nm, rx, 0.70) for (nm, rx) in cards]
    if click_confirm:
        rows.append(("确定", 0.60, 0.894))
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: ("in_run" if gone else "station_select"),
                        raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", stage_area), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: s in ("战斗", "精英", "空白", "商店", "首领", "休整"),
                        raising=False)
    # ★ 2026-12-15：**测试不能写真实 runtime_state.json**（上次把 last_selected_area 污染成「战斗」）
    import tempfile as _tf
    _tmp = os.path.join(_tf.gettempdir(), "dsh_test_runtime_state_%d.json" % os.getpid())
    monkeypatch.setattr(R, "_runtime_state_path", lambda: Path(_tmp), raising=False)
    return R, clicks


def test_no_card_text_means_no_blind_click(monkeypatch):
    """读不到卡名 ⇒ 一次都不点（旧实现会盲点三个坐标）。"""
    R, clicks = _stub_env(monkeypatch, [], click_confirm=False)
    ok, why = R._handle_station_select()
    assert ok is False
    assert "没识别到站点卡类型" in why
    assert clicks == [], "读不到卡名不许点任何东西"


def test_normal_path_picks_best_and_confirms(monkeypatch):
    """候选=[精英, 战斗] ⇒ 战斗优先（空白>商店>战斗>精英）。"""
    R, clicks = _stub_env(monkeypatch, [("精英", 0.25), ("战斗", 0.60)])
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.60, 0.55), "点的是**战斗那张卡**（不是按名字写死的坐标）"
    assert len(clicks) == 2, "还需要点一次「确定」"


def test_missing_confirm_returns_false(monkeypatch):
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], click_confirm=False)
    ok, why = R._handle_station_select()
    assert ok is False and "没找到「确定」" in why


def test_unsupported_area_is_blocked(monkeypatch):
    """FMEA M3：选进了清单外的区域（例如当年级别的「冒险」）⇒ BLOCKED。"""
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], stage_area="冒险")
    ok, why = R._handle_station_select()
    assert ok is False
    assert "BLOCKED_UNSUPPORTED_AREA" in why


def test_still_on_station_is_false(monkeypatch):
    R, _ = _stub_env(monkeypatch, [("战斗", 0.60)], gone=False)
    ok, why = R._handle_station_select()
    assert ok is False and "界面仍在" in why

def test_out_of_table_card_name_warns(monkeypatch):
    """M6：卡面带里出现**清单外**的短词 ⇒ 走告警分支（不崩、不误当卡名）。"""
    R = _R()
    rows = [("新区域", 0.30, 0.70), ("战斗", 0.60, 0.70), ("123", 0.50, 0.70)]
    cards = R._station_cards_from_rows(rows)
    assert [c[0] for c in cards] == ["战斗"], "清单外的词不许被当卡名"


def test_selected_area_is_persisted(monkeypatch):
    """选卡成功 ⇒ 记下 `last_selected_area`（L4′ 来源一致用）。"""
    R, clicks = _stub_env(monkeypatch, [("战斗", 0.60)])
    saved = {}
    monkeypatch.setattr(R, "_save_last_selected_area",
                        lambda n, expect_cur=None: saved.update(area=n, expect_cur=expect_cur),
                        raising=False)
    ok, _why = R._handle_station_select()
    assert ok is True
    assert saved.get("area") == "战斗"
    assert saved.get("expect_cur") == "1", "必须带阶段号（L4′ 按它判断记录是否过期）"

def test_no_frame_and_ocr_exception(monkeypatch):
    """抓帧失败 / OCR 抛异常 ⇒ 两条早退分支（不许崩）。"""
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: None, raising=False)
    ok, why = R._handle_station_select()
    assert ok is False and "抓帧失败" in why

    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)

    def _boom(*_a, **_k):
        raise RuntimeError("ocr boom")

    monkeypatch.setattr(R, "_ocr_frame_norm", _boom, raising=False)
    ok, why = R._handle_station_select()
    assert ok is False and "没识别到站点卡类型" in why


def test_confirm_ocr_exception_is_swallowed(monkeypatch):
    """第二次 OCR（找「确定」）抛异常 ⇒ 记 warning 并返回 False，不崩。"""
    R, clicks = _stub_env(monkeypatch, [("战斗", 0.60)])
    calls = {"n": 0}
    orig = R._ocr_frame_norm

    def _second_boom(*a, **k):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("second ocr boom")
        return orig(*a, **k)

    monkeypatch.setattr(R, "_ocr_frame_norm", _second_boom, raising=False)
    ok, why = R._handle_station_select()
    assert ok is False and "没找到「确定」" in why


def test_stage_key_exception_is_handled(monkeypatch):
    """选完后 `_stage_key()` 抛异常 ⇒ 当空处理（不崩，按「界面仍在」返回）。"""
    R, clicks = _stub_env(monkeypatch, [("战斗", 0.60)])

    def _boom(*_a, **_k):
        raise RuntimeError("stage boom")

    monkeypatch.setattr(R, "_stage_key", _boom, raising=False)
    ok, _why = R._handle_station_select()
    assert ok is True, "读不到阶段行时不应影响「界面已离开」的结论"


# ---------------------------------------------------------------- 重抽（作者 2026-12-16）
#   「没有战斗类以及更高优先级的站点卡 ⇒ 重抽；重抽次数用尽 ⇒ 按优先级选」


def test_redraw_when_no_battle_tier_then_pick_new_card(monkeypatch):
    """候选只有奇遇/铸造 ⇒ 点重抽 ⇒ 新卡有 空白/战斗 ⇒ 放弃重抽按优先级选 空白。"""
    R = _R()
    clicks = []
    seq = [
        [("奇遇", 0.30, 0.70), ("铸造", 0.55, 0.70)],
        [("当前没有可重抽次数", 0.5, 0.5)] if False else [],
        [("空白", 0.30, 0.70), ("战斗", 0.55, 0.70)],
        [("确定", 0.60, 0.894)],
    ]
    it = iter(seq)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(next(it)), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", "战斗"), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: True, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_last_selected_area", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_runtime_state_path", lambda: __import__('pathlib').Path(__import__('tempfile').gettempdir()) / 'dsh_test_runtime_state_redraw.json', raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.389, 0.896), "第一下必须是点「重抽」"
    assert clicks[1] == (0.30, 0.55), "重抽后选的是 空白 那张（优先级最高）"
    assert len(clicks) == 3, "重抽 → 点卡 → 确定"


def test_redraw_times_used_up_breaks_loop(monkeypatch):
    """「重抽0」在准星里 ⇒ 次数用尽 → 不点重抽，直接按优先级选。"""
    R, clicks = _stub_env(monkeypatch, [("奇遇", 0.30), ("铸造", 0.55)], click_confirm=True)
    rows = [("奇遇", 0.30, 0.70), ("铸造", 0.55, 0.70), ("重抽0", 0.39, 0.90), ("确定", 0.60, 0.894)]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows), raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert (0.389, 0.896) not in clicks, "次数用尽不点重抽"


def test_redraw_cannot_redraw_popup_breaks(monkeypatch):
    """点重抽后 OCR 读到「当前无法重抽」⇒ 停，直接按优先级选（只点了重抽一下）。"""
    R = _R()
    clicks = []
    seq = [
        [("奇遇", 0.30, 0.70), ("铸造", 0.55, 0.70)],
        [("当前无法重抽", 0.5, 0.5)],
        [("确定", 0.60, 0.894)],
    ]
    it = iter(seq)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(next(it)), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", "战斗"), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: True, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_last_selected_area", lambda *a, **k: None, raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.389, 0.896), "点了重抽"
    assert clicks[1][1] == 0.55, "然后选了铸造（重抽前的候选里最优）"


def test_redraw_finds_no_cards_returns_false_no_crash(monkeypatch):
    """重抽之后读不到卡 ⇒ 返回 False（旧写法会 next() 抛 StopIteration）。"""
    R = _R()
    clicks = []
    seq = [
        [("奇遇", 0.30, 0.70)],
        [],
        [],
    ]
    it = iter(seq)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(next(it)), raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    ok, why = R._handle_station_select()
    assert ok is False and "重抽后没识别到站点卡类型" in why


def test_redraw_new_ocr_exception_breaks(monkeypatch):
    """重抽后 OCR 抛异常 ⇒ 循环 break，不死循环，回落到旧候选继续点卡/确定。"""
    R = _R()
    clicks = []
    n = {"i": 0}
    def _ocr(*a, **k):
        n["i"] += 1
        if n["i"] == 1:
            return [("奇遇", 0.30, 0.70), ("铸造", 0.55, 0.70)]
        if n["i"] == 2:
            return []
        if n["i"] == 3:
            raise RuntimeError("ocr boom")
        return [("确定", 0.60, 0.894)]
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", _ocr, raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", "战斗"), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: True, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_last_selected_area", lambda *a, **k: None, raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why


def _redraw_env(monkeypatch, seq, *, decide_boom=False, auto_boom=False, save_boom=False,
                best_of=None):
    """重抽循环用的通用打桩：OCR 按 seq 依次返回；返回 (R, clicks)。"""
    R = _R()
    clicks = []
    it = iter(seq)

    def _ocr(*a, **k):
        return list(next(it, []))

    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", _ocr, raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", "战斗"), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: True, raising=False)
    if decide_boom:
        def _fb(*a, **k):
            raise RuntimeError("decide boom")
        monkeypatch.setattr(R, "_decide", _fb, raising=False)
    else:
        monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    if save_boom:
        def _fs(*a, **k):
            raise RuntimeError("save boom")
        monkeypatch.setattr(R, "_save_last_selected_area", _fs, raising=False)
    else:
        monkeypatch.setattr(R, "_save_last_selected_area", lambda *a, **k: None, raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    if auto_boom:
        def _fa(*a, **k):
            raise RuntimeError("auto boom")
        monkeypatch.setattr(auto, "click_element", _fa, raising=False)
    else:
        monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    if best_of is not None:
        from sr_od.app.div_uni.m7a_port import station_policy as _SP
        monkeypatch.setattr(_SP, "best_of", best_of, raising=False)
    return R, clicks


def test_best_none_initial_returns_false(monkeypatch):
    """初始 best_of 返回 None ⇒ False「挑不出最优站点」（覆盖 6773 行）。"""
    R, _c = _redraw_env(monkeypatch, [[("战斗", 0.60, 0.70)]],
                        best_of=lambda c: None)
    ok, why = R._handle_station_select()
    assert ok is False and "挑不出最优站点" in why


def test_redraw_best_none_after_returns_false(monkeypatch):
    """重抽后 best_of 返回 None ⇒ False「重抽后挑不出最优站点」（覆盖 6817 行）。"""
    calls = {"n": 0}
    def _bo(c):
        calls["n"] += 1
        return None if calls["n"] >= 2 else "铸造"
    R, _c = _redraw_env(monkeypatch, [
        [("奇遇", 0.30, 0.70), ("铸造", 0.55, 0.70)],
        [],
        [("奇遇", 0.30, 0.70)],
    ], best_of=_bo)
    ok, why = R._handle_station_select()
    assert ok is False and "重抽后挑不出最优站点" in why


def test_redraw_decide_exception_does_not_break_flow(monkeypatch):
    """_decide 抛异常 ⇒ 被 except 吞掉，重抽照常（覆盖 6788-6789 行）。"""
    R, clicks = _redraw_env(monkeypatch, [
        [("奇遇", 0.30, 0.70)],
        [],
        [("空白", 0.30, 0.70)],
        [("确定", 0.60, 0.894)],
    ], decide_boom=True)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.389, 0.896)


def test_redraw_second_ocr_exception_treated_as_no_block(monkeypatch):
    """重抽后第一次 OCR（查无法重抽）抛异常 ⇒ `_rows_rd=[]`，继续确认+重读（覆盖 6794-6795）。"""
    R = _R()
    clicks = []
    n = {"i": 0}
    def _ocr(*a, **k):
        n["i"] += 1
        if n["i"] == 1:
            return [("奇遇", 0.30, 0.70)]
        if n["i"] == 2:
            raise RuntimeError("ocr boom")
        if n["i"] == 3:
            return [("空白", 0.30, 0.70)]
        return [("确定", 0.60, 0.894)]
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", _ocr, raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)), raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("1", "13", "?", "战斗"), raising=False)
    monkeypatch.setattr(R, "_is_known_area", lambda s: True, raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_last_selected_area", lambda *a, **k: None, raising=False)
    from sr_od.app.div_uni.m7a_compat import auto
    monkeypatch.setattr(auto, "click_element", lambda *a, **k: True, raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.389, 0.896)


def test_redraw_confirm_click_exception_swallowed(monkeypatch):
    """auto.click_element(confirm) 抛异常 ⇒ log.debug 后继续重读（覆盖 6802-6803）。"""
    R, clicks = _redraw_env(monkeypatch, [
        [("奇遇", 0.30, 0.70)],
        [],
        [("空白", 0.30, 0.70)],
        [("确定", 0.60, 0.894)],
    ], auto_boom=True)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[-1] == (0.60, 0.894)


def test_save_last_selected_area_exception_swallowed(monkeypatch):
    """写 last_selected_area 抛异常 ⇒ 被 except 吞掉（覆盖 6858-6859）。"""
    R, _c = _redraw_env(monkeypatch, [
        [("空白", 0.30, 0.70)],
        [("确定", 0.60, 0.894)],
    ], save_boom=True)
    ok, why = R._handle_station_select()
    assert ok is True, why


def test_zhuanhua_new_area_ranks_before_battle(monkeypatch):
    """2026-12-18：新区域「转化」（常规演算·星阶模式，战斗类）——作者定优先级排在 战斗 前面。"""
    from sr_od.app.div_uni.m7a_port import station_policy as SP

    assert "转化" in SP.ALL_STATIONS
    assert SP.rank("转化") < SP.rank("战斗")
    assert "转化" in SP.STATION_PRIORITY[:4], "应在「可接受集合」里（不触发重抽）"
    # 候选=[转化] 单卡页（实测 0.549,0.719）⇒ 选 转化 → 点卡 → 确定
    R, clicks = _stub_env(monkeypatch, [("转化", 0.55)], stage_area="转化")
    monkeypatch.setattr(R, "_is_known_area", lambda s: s == "转化", raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[0] == (0.55, 0.55), clicks


def test_confirm_accepts_partial_ding_only(monkeypatch):
    """2026-12-21 run47：点卡后「区域说明」版里 OCR 只读到「定」⇒ 必须接受并点击（原判据要求「确定」恒 False）。"""
    R, clicks = _stub_env(monkeypatch, [("战斗", 0.60)], click_confirm=False)
    rows = [("战斗", 0.60, 0.70), ("定", 0.60, 0.894)]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows), raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[-1] == (0.60, 0.894), clicks


def test_confirm_retry_waits_for_button(monkeypatch):
    """点卡后按钮还没出现 ⇒ 轮询 2s 内出现就点（不再一次失败就放弃）。"""
    import time as _real
    import types
    R, clicks = _stub_env(monkeypatch, [("战斗", 0.60)], click_confirm=False)
    calls = {"n": 0}
    cards = [("战斗", 0.60, 0.70)]
    def _ocr(*a, **k):
        calls["n"] += 1
        if calls["n"] <= 2:
            return list(cards)
        return list(cards) + [("确定", 0.60, 0.894)]
    monkeypatch.setattr(R, "_ocr_frame_norm", _ocr, raising=False)
    monkeypatch.setattr(R, "time", types.SimpleNamespace(sleep=lambda s: None, monotonic=_real.monotonic),
                        raising=False)
    ok, why = R._handle_station_select()
    assert ok is True, why
    assert clicks[-1] == (0.60, 0.894)


def test_station_card_noise_not_warned(caplog):
    """2026-12-21 run47：卡面带里的「等级」「m」是标签/噪声，不是新区域类型 ⇒ 不许报警。"""
    import logging
    R = _R()
    rows = [("等级", 0.50, 0.70), ("m", 0.52, 0.72), ("首领", 0.50, 0.70)]
    with caplog.at_level(logging.WARNING):
        cards = R._station_cards_from_rows(rows)
    assert [c[0] for c in cards] == ["首领"]
    assert not any("清单外的文字" in m for m in caplog.messages), caplog.messages


def test_station_card_real_new_word_still_warns(caplog):
    """真的清单外短词（长度≥2 且不是噪声）仍要报警。"""
    import logging
    R = _R()
    rows = [("新区域", 0.30, 0.70), ("战斗", 0.60, 0.70)]
    with caplog.at_level(logging.WARNING):
        R._station_cards_from_rows(rows)
    assert any("清单外的文字" in m for m in caplog.messages), caplog.messages


def test_station_card_ascii_fragments_not_warned(caplog):
    """2026-12-21 run48：卡面带里的 'mm'/'PEL'/'FEL'/'PELF'（OCR 读断的等级标签）不算表外区域。"""
    import logging
    R = _R()
    rows = [("mm", 0.50, 0.70), ("PELF", 0.30, 0.66), ("FEL", 0.45, 0.70), ("战斗", 0.60, 0.70)]
    with caplog.at_level(logging.WARNING):
        cards = R._station_cards_from_rows(rows)
    assert [c[0] for c in cards] == ["战斗"]
    assert not any("清单外的文字" in m for m in caplog.messages), caplog.messages
