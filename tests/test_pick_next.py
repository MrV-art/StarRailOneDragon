# -*- coding: utf-8 -*-
"""动作后验 = 预期下一个节点：pick_* 三个动作（2026-12-16 作者：「接吧，都接吧」）。

背景：`run_table`（进/退场表）已经有「动作后 = nxt」后验；但每日流程真正走的
`pick_choice / pick_station / pick_mask` 是 `_flow_step_once_raw` 直接调 `_act()`，
不走 run_table，之前仍是**否定式**（`!= "choice"` / `!= "station"` / `!= "mask"`：
只要离开原状态就算成功，跳到错的地方也不报警）。

现在：`ui_flow.PICK_NEXT_ALLOW` 登记每个动作的 '预期下一个节点' 允许集，
`_act` 的后验改为「到了允许集才算成功；去了别的状态 ⇒ warning + False」。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

UF = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py"
RUN = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_allow_sets_registered():
    from sr_od.app.div_uni.m7a_port import ui_flow

    allow = ui_flow.PICK_NEXT_ALLOW
    for k in ("pick_choice", "pick_station", "pick_mask"):
        assert k in allow and isinstance(allow[k], tuple) and allow[k], k
    assert "station" in allow["pick_choice"] and "popup_close" in allow["pick_choice"]
    assert "in_run" in allow["pick_station"]
    assert "choice" in allow["pick_mask"]


def test_source_uses_allow_sets():
    src = UF.read_text(encoding="utf-8")
    for k in ("pick_choice", "pick_station", "pick_mask"):
        assert ('PICK_NEXT_ALLOW["%s"]' % k) in src, "%s 的后验没接预期节点" % k
    assert "def _next_state_fail" in src
    # 旧的否定式写法不许再直接 return True
    assert 'if st != "choice":\n            log.info' not in src


def test_runner_station_uses_expected_next():
    src = RUN.read_text(encoding="utf-8")
    assert "动作后没到预期节点" in src


def test_pick_mask_allowed_and_unexpected(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner, ui_flow

    rows = [("敷衍面具", 0.25, 0.82), ("确定", 0.82, 0.89)]
    monkeypatch.setattr(runner, "_ocr_frame_norm", lambda *a, **k: rows)
    monkeypatch.setattr(runner, "_send_click_norm", lambda *a, **k: True)
    monkeypatch.setattr(runner, "_decide", lambda *a, **k: None)
    monkeypatch.setattr(ui_flow.time, "sleep", lambda *_: None)

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    assert ui_flow._act(("pick_mask",)) is True, "到了预期节点（in_run）应算成功"

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "event_panel")
    assert ui_flow._act(("pick_mask",)) is False, "去了预期集外的状态 ⇒ 不许谎报成功"


def test_pick_choice_allowed_and_unexpected(monkeypatch):
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow

    monkeypatch.setattr(CH, "pick_card", lambda f: (0, {"rule": "x"}))
    monkeypatch.setattr(CH, "selected_index", lambda f: 0)
    monkeypatch.setattr(CH, "card_point", lambda f, i: (960, 840))
    monkeypatch.setattr(DU, "screenshot", lambda: None)
    monkeypatch.setattr(DU, "click_phys", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow, "_click_button_text", lambda *a, **k: True)
    monkeypatch.setattr(ui_flow.time, "sleep", lambda *_: None)

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "in_run")
    assert ui_flow._act(("pick_choice",)) is True

    monkeypatch.setattr(ui_flow, "detect_state", lambda: "world")
    assert ui_flow._act(("pick_choice",)) is False


def test_left_choice_reinvalidates_snapshot():
    """★ pick_choice 的 _left_choice 每轮也要作废 P1 快照（转场慢 >0.8s 时否则一直读旧帧）。"""
    from sr_od.app.div_uni.m7a_port import ui_flow

    src = ui_flow.__file__
    import io as _io
    body = _io.open(src, encoding="utf-8").read()
    i = body.index("def _left_choice(")
    # 2026-12-31（优化 ① 确认后早退）：中间插入了 frame_sim 帧差块（~1.2k 字）⇒ 窗 900→2600
    seg = body[i:i + 2600]
    assert "_obs_invalidate()" in seg

