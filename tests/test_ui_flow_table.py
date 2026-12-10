# -*- coding: utf-8 -*-
"""离线回归：差分宇宙「进场/退场」表驱动（``m7a_port/ui_flow.py``）。

数据来自 2026-12-06 22:35–22:48 人工走通的实机录制（``screens.jsonl`` 共 3234 帧），
挑出 7 个状态各 3 帧存成 ``tests/data/ui_flow_frames.jsonl``（**判据独立于被测代码**）。

三层断言：
1. **状态识别**：每帧的 OCR 文本喂 ``classify()``，必须等于人工标注的状态（无歧义、无漏判）；
2. **表的硬不变量**：``EXIT`` 不含「结束并结算」、``STEPS`` 不含「前往模拟宇宙」、
   每行都有判据/动作/下一状态（``self_check()`` 返回空）；
3. **覆盖率**：录制里出现过的状态，``STEPS`` 或 ``EXIT`` 必须都有出边
   （否则跑起来会掉进 ``BLOCKED_UNKNOWN_*``）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

FRAMES = _HERE / "data" / "ui_flow_frames.jsonl"


def _load_frames() -> list[dict]:
    if not FRAMES.is_file():
        pytest.skip(f"缺回归数据：{FRAMES}")
    out = []
    for line in FRAMES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _ui_flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def test_frames_exist_and_cover_seven_states():
    frames = _load_frames()
    states = {f["expected"] for f in frames}
    assert states >= {"world", "menu", "guide", "fenxiang", "du_tab", "du_home", "in_run"}, \
        f"覆盖不全：{sorted(states)}"
    assert len(frames) >= 15, f"样本太少：{len(frames)}"


def test_table_hard_invariants():
    bad = _ui_flow().self_check()
    assert bad == [], "表违反硬不变量：\n" + "\n".join(bad)


@pytest.mark.parametrize("frame", _load_frames(), ids=lambda f: f"{f['expected']}@{f['ts']}")
def test_classify_matches_annotation(frame):
    got = _ui_flow().classify(frame["texts"])
    assert got == frame["expected"], (
        f"标注={frame['expected']} 实际={got}\n文本={frame['texts'][:200]}")


def test_every_observed_state_has_out_edge():
    """录制里出现过的状态，表里必须有出边（否则运行时直接 BLOCKED）。"""
    flow = _ui_flow()
    have = {row[0] for row in flow.STEPS} | {row[0] for row in flow.EXIT}
    observed = {f["expected"] for f in _load_frames()}
    missing = observed - have
    assert not missing, f"这些状态没有出边：{sorted(missing)}"


def test_forbidden_texts_never_in_tables():
    """判据文字可以出现（用来认界面），**动作**里绝不能出现。"""
    flow = _ui_flow()
    for row in flow.EXIT:
        assert "结束并结算" not in str(row[2]), f"EXIT 行 {row[0]} 的动作含「结束并结算」"
    for row in flow.STEPS + flow.EXIT:
        assert "前往模拟宇宙" not in str(row[2]), f"{row[0]} 的动作含「前往模拟宇宙」"


def test_esc_only_in_allowed_rows():
    flow = _ui_flow()
    allowed = {"in_run", "world", "du_home", "du_tab", "fenxiang", "guide", "menu"}
    for tbl_name, tbl in (("STEPS", flow.STEPS), ("EXIT", flow.EXIT)):
        for state, _keys, action, _nxt in tbl:
            if action[0] == "esc":
                assert state in allowed, f"{tbl_name} 行 {state} 不该用 ESC"

def test_leave_to_world_refuses_in_battle(monkeypatch):
    """★ 2026-12-10：战斗中暂离会被游戏拒绝（白按 ESC）⇒ 退场必须直接拒，且不发任何输入。"""
    flow = _ui_flow()
    sent = []

    monkeypatch.setattr(flow, "detect_state", lambda: "in_run")
    monkeypatch.setattr(flow, "_in_battle", lambda: True)
    monkeypatch.setattr(flow, "_act", lambda action: sent.append(action) or True)

    ok, why = flow.leave_to_world()
    assert ok is False
    assert why == "IN_BATTLE"
    assert sent == [], f"战斗中不该发任何动作，实际发了 {sent}"


def test_leave_to_world_allows_when_not_in_battle(monkeypatch):
    """不在战斗中 ⇒ 照常走（这里把目标状态设成 world，直接返回成功）。"""
    flow = _ui_flow()
    monkeypatch.setattr(flow, "detect_state", lambda: "world")
    monkeypatch.setattr(flow, "_in_battle", lambda: False)

    ok, why = flow.leave_to_world()
    assert ok is True
    assert why == "world"
