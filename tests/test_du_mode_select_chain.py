# -*- coding: utf-8 -*-
"""2026-12-21 run42：模式选择页（du_mode_select）本身**没有「继续进度」** —— 要先点「周期演算」卡。

现象：flow#12~15 连续 `重置：区域 … 没有精确等于「继续进度」的文字；区域内文字=['拟合等级已到上限']`
⇒ 每轮空转。修：`du_mode_select` 分支点不到继续进度时回退既有入口链 `entry.navigate_to_mode_select()`
（它自己会点卡 → 继续进度/开始挑战）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_du_mode_select_falls_back_to_entry_chain():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(
        encoding="utf-8")
    assert "走入口链 navigate_to_mode_select" in src, "du_mode_select 分支要回退入口链"
    # 入口链是唯一实现：不要在那里另写一套点卡逻辑
    assert "MODE_CARD_STD" not in src, "不另写点卡坐标（用 entry.MODE_CARD_STD）"
