# -*- coding: utf-8 -*-
"""回归：门已睁眼时，`_flow_step_once_raw` 不许把「交给走门分支」当动作返回。

2026-12-11 09:54 连续跑实录（9/13 首领区怪已清）：
    flow#6~#13 连续 8 步同一句
      「战斗区（首领）⇒ 门已睁眼（本区已清完）⇒ 不走位找怪，交给走门分支」
    ⇒ 每轮什么都没做 ⇒ 判定卡住 ⇒ 09:55:03 强制重置（白丢一次 45 秒重置）。

约定：这类"交接说明"不是动作；出现时必须当轮落到门决策表真正执行。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

RUNNER = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_handoff_is_guarded_in_source():
    src = RUNNER.read_text(encoding="utf-8")
    assert 'if "交给走门分支" not in _b:' in src, "必须判断交接结论，不能当动作返回"
    assert "本轮不返回，直接进入走门决策" in src


def test_battle_step_still_returns_handoff_text():
    """`_battle_step` 里那句交接说明保留（它本身没错，错的是调用方直接返回）。"""
    src = RUNNER.read_text(encoding="utf-8")
    assert "交给走门分支" in src
    assert src.count("交给走门分支") >= 2, "至少保留 _battle_step 的说明 + 调用方的判断"


def test_loop_stuck_guard_exists():
    """连续跑必须保留"连续 N 步同结论 ⇒ 判卡住"的保护（本次就是它救的场）。"""
    src = RUNNER.read_text(encoding="utf-8")
    assert "判定卡住" in src, "_our_loop 里的「连续 N 步同结论 ⇒ 判卡住」保护不能丢"
