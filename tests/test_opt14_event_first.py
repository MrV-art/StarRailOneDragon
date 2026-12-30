# -*- coding: utf-8 -*-
"""优化 14（2026-12-30，作者选 A）：决策表**事件优先于门**。

现场（14:00:53~14:01:24，10/13 铸造区）：门偶发判成 open（宽=149）⇒ 旧决策表第 1 条
「睁眼门 ⇒ 走门」无条件压过事件 ⇒ 在「事件」与「睁眼门」之间来回转头 4 次才回到事件。
现在：有事件（`_has_event_now`）时先做事件；事件做完画框消失才走门。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_decision_table_event_first_when_event_present():
    src = RUNNER.read_text(encoding="utf-8")
    assert 'if _door_state == "open" and _door_box and not _has_event_now:' in src
    assert 'if _door_state == "open" and _door_box:' not in src, "旧的无条件门优先条件不该还在"
    # 其余门分支不动
    assert 'if _door_state == "open" and not _door_box:' in src
    assert 'if _door_state in ("closed", "unknown") and not _has_event_now:' in src
