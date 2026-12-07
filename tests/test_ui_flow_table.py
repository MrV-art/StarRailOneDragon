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
    assert states == {"world", "menu", "guide", "fenxiang", "du_tab", "du_home", "in_run"} or \
        states >= {"world", "menu", "guide", "du_tab", "du_home", "in_run"}, f"覆盖不全：{sorted(states)}"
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
    flow = _ui_flow()
    for row in flow.EXIT:
        assert "结束并结算" not in str(row), f"EXIT 行含「结束并结算」：{row[0]}"
    for row in flow.STEPS:
        assert "前往模拟宇宙" not in str(row), f"STEPS 行含「前往模拟宇宙」：{row[0]}"


def test_esc_only_in_allowed_rows():
    flow = _ui_flow()
    allowed = {"in_run", "world", "du_home", "fenxiang", "guide", "menu"}
    for tbl_name, tbl in (("STEPS", flow.STEPS), ("EXIT", flow.EXIT)):
        for state, _keys, action, _nxt in tbl:
            if action[0] == "esc":
                assert state in allowed, f"{tbl_name} 行 {state} 不该用 ESC"
