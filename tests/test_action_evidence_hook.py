# -*- coding: utf-8 -*-
r"""动作级持续存证 —— 所有输入原语（2026-12-28 作者：「能录一万帧呢，空间够用，不用担心」）。

`flow_step_once` 每步一帧之外，把**每次输入动作**也记一帧进 evidence + frame_watch：
  · `automation._ACTION_HOOKS` 挂 `runner._action_evidence_hook`（automation / frame_ops / asud 的原语
    都走这个公共钩子；`_obs_begin()` 时注册，幂等）；
  · runner 的 `_send_click_norm` / `_send_key_raw(up=False)` 也调 `_notify_input_action()`
    （原先只 `_obs_invalidate()`，不走钩子 ⇒ 这些点击/按键没帧）。
只写盘 + 日志，不改任何判定/动作。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_action_evidence_hook_records_evidence_and_watch(tmp_path, monkeypatch):
    from sr_od.app.div_uni.m7a_port import evidence, frame_watch, runner as R

    img = np.zeros((60, 80, 3), dtype=np.uint8)
    monkeypatch.setattr(evidence, "FRAMES", tmp_path / "frames")
    monkeypatch.setattr(evidence, "KEEP", tmp_path / "frames" / "_keep")
    seen = []
    monkeypatch.setattr(frame_watch, "observe", lambda frame, flow_seq=0, tag="": seen.append(tag))
    monkeypatch.setattr(R, "_frame_grab_uncached", lambda: img)

    R._action_evidence_hook()
    evidence.flush()      # ★ 2026-12-28：后台线程写盘 → 断言前先 flush

    assert seen == ["action:input"]
    days = [d for d in (tmp_path / "frames").iterdir() if d.is_dir()]
    assert len(days) == 1
    lines = (days[0] / "index.jsonl").read_text(encoding="utf-8").splitlines()
    assert any('"kind": "action"' in ln and '"action": "input"' in ln and '"flowSeq"' in ln for ln in lines)


def test_action_evidence_hook_skips_non_frame(monkeypatch):
    """单测 fake 返回的不是帧（如 str）⇒ 跳过，不去 cv2.imencode 报错/污染。"""
    from sr_od.app.div_uni.m7a_port import evidence, runner as R

    called = []
    monkeypatch.setattr(R, "_frame_grab_uncached", lambda: "FRAME1")
    monkeypatch.setattr(evidence, "record", lambda *a, **k: called.append(1))
    R._action_evidence_hook()
    assert called == []


def test_obs_begin_registers_action_evidence_hook(monkeypatch):
    from sr_od.app.div_uni.m7a_compat import automation as A
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_frame_grab_uncached", lambda: None)
    monkeypatch.setattr(A, "_ACTION_HOOKS", [])
    R._obs_begin()
    try:
        assert R._action_evidence_hook in A._ACTION_HOOKS
        R._obs_begin()
        assert A._ACTION_HOOKS.count(R._action_evidence_hook) == 1, "重复注册"
    finally:
        R._obs_end()


def test_send_primitives_notify_action_hook():
    """`_send_click_norm` 与 `_send_key_raw(按下)` 必须通知动作钩子（否则这些点击/按键没帧）。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    for prim in ("def _send_click_norm(", "def _send_key_raw("):
        i = src.index(prim)
        j = src.index("\ndef ", i + 5)
        seg = src[i:j]
        assert "_notify_input_action()" in seg, prim
    i = src.index("def _send_key_raw(")
    j = src.index("\ndef ", i + 5)
    assert "if ok and not up:" in src[i:j], "键盘只在按下时通知（up 不记，免得一按两帧）"


def test_rel_move_rel_drag_notify_action_hook():
    """转视角（_rel_move / _rel_drag）也是输入动作 ⇒ 必须通知钩子（否则转镜头没帧）。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    for prim in ("def _rel_move(", "def _rel_drag("):
        i = src.index(prim)
        j = src.index("\ndef ", i + 5)
        assert "_notify_input_action()" in src[i:j], prim


def test_div_uni_app_registers_hook_at_start():
    """app 一启动就挂钩子 ⇒ 进局前（入口链 / 读分 / 暂离）的动作也有帧。"""
    src = (ROOT / "src/sr_od/application/div_uni/div_uni_app.py").read_text(encoding="utf-8")
    assert "_ensure_action_evidence_hook" in src


def test_action_evidence_hook_merges_click_detail(tmp_path, monkeypatch):
    """★ 2026-12-29（作者 A）：click_phys 的点击明细（x/y/前台/SendInput 返回值）要进 evidence input 记录，
    用完清掉（免得粘到别的 input 记录上）。"""
    from sr_od.app.div_uni.m7a_compat import frame_ops as F
    from sr_od.app.div_uni.m7a_port import evidence, frame_watch, runner as R

    img = np.zeros((60, 80, 3), dtype=np.uint8)
    monkeypatch.setattr(evidence, "FRAMES", tmp_path / "frames")
    monkeypatch.setattr(evidence, "KEEP", tmp_path / "frames" / "_keep")
    monkeypatch.setattr(frame_watch, "observe", lambda *a, **k: None)
    monkeypatch.setattr(R, "_frame_grab_uncached", lambda: img)
    monkeypatch.setattr(F, "_LAST_ACTION_DETAIL",
                        {"x": 3380, "y": 1912, "fg": True, "mv": True, "click_ok": True})
    R._action_evidence_hook()
    evidence.flush()
    days = [d for d in (tmp_path / "frames").iterdir() if d.is_dir()]
    lines = (days[0] / "index.jsonl").read_text(encoding="utf-8").splitlines()
    import json as _json
    rec = [ _json.loads(x) for x in lines if _json.loads(x).get("kind") == "action" ][0]
    assert rec["extra"].get("x") == 3380 and rec["extra"].get("y") == 1912
    assert rec["extra"].get("fg") is True and rec["extra"].get("click_ok") is True
    assert "flowSeq" in rec["extra"]
    assert F._LAST_ACTION_DETAIL == {}, "明细用完要清（免得粘到别的 input 记录上）"

def test_entry_paths_ensure_action_evidence_hook():
    """★ 2026-12-29（作者「连续和单步应该同步」）：入口链（不走 flow_step_once）也要挂
    动作存证钩子 —— 20:36–20:38 那 2 分钟点击没 input 记录（cur/fg2/gap 也没了）就是缺这一步。"""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    rs = (root / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = rs.index("def _handle_choice_page() -> bool:")
    assert "_ensure_action_evidence_hook()" in rs[i:i + 2500], "_handle_choice_page 要补挂钩子"
    i2 = rs.index("def _handle_panels_until_stage(")
    assert "_ensure_action_evidence_hook()" in rs[i2:i2 + 1400], "_handle_panels_until_stage 要补挂钩子"
    uf = (root / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    j = uf.index("def _act(action: tuple) -> bool:")
    assert "_ensure_action_evidence_hook()" in uf[j:j + 1000], "ui_flow._act 要补挂钩子"
