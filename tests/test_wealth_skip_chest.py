# -*- coding: utf-8 -*-
"""2026-12-30（作者裁 B）：财富区**不识别宝箱**、直接绕路找门。

实机 20:01~20:04（6/13 财富区）：门被宝箱+黑框挡住 ⇒ `_door_lock_state`=(None,None)（no_body）
⇒ 门态 unknown ⇒ 旧「盲走」直行 12 步（找宝箱 F 提示「贵重战利品」）碰不到 ⇒ BLOCKED →
重置 → 继续进度 → 同区 → 死循环（20:04:50 / 20:09:25）。
作者裁 B：不改门检测（A 可能带来别的问题）；**不按宝箱 F 提示**，改「直走 + 左右交替偏一点」
绕路找门，只认「随意门」F 提示。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

RUNNER = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _blind_walk_block() -> str:
    src = RUNNER.read_text(encoding="utf-8")
    start = src.index('if _door_state in ("closed", "unknown") and not _has_event_now:')
    end = src.index("_exit_door_strict(allow_search=True)", start)
    return src[start:end]


def test_blind_walk_only_presses_door_label():
    """不识别宝箱：盲走分支的 F 提示只认「随意门」，不再按 战利品/贵重战利品 等。"""
    block = _blind_walk_block()
    assert "_is_random_door_label(_lab_bw)" in block
    assert "_should_press_f(_lab_bw)" not in block
    assert "_is_random_door_label(_lab2)" in block
    assert "_should_press_f(_lab2)" not in block


def test_blind_walk_detours_left_right_instead_of_straight_only():
    """绕路找门：每步直走前左右交替偏一点（a ↔ d）。"""
    block = _blind_walk_block()
    assert '_strafe_checked("a" if (_n_bw % 2 == 0) else "d"' in block
    assert "_door_walk_step(_step_bw, _w_bw)" in block
