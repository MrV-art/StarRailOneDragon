# -*- coding: utf-8 -*-
"""2026-12-31（优化 ①「确认后早退」，作者「按顺序来」）：选择页确认后的轮询先做便宜帧差。

`_left_choice` 原来每轮固定 sleep 0.5 + `detect_state()` 整屏 OCR (~2 s)；界面已变也要等 OCR 回来。
现在：先 frame_sim.signature/compare（~ms）跟点确认前的 page_frame 比——**一模一样**就只睡 0.25 s
继续瞧，**一有变化**再跑 detect_state（判据完全不变）。
"""
from __future__ import annotations

from pathlib import Path

_UI = Path(__file__).resolve().parents[1] / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py"


def test_left_choice_early_exit_uses_frame_sim():
    src = _UI.read_text(encoding="utf-8")
    i = src.index("def _left_choice(")
    seg = src[i:i + 2600]
    assert "from sr_od.app.div_uni.m7a_port import frame_sim as _FS_lt" in seg
    assert "_base_sig = _FS_lt.signature(page_frame)" in seg
    assert "_FS_lt.compare(_base_sig, _FS_lt.signature(_f_now))" in seg
    assert 'continue                  # 画面还没动 ⇒ 不跑 detect_state' in seg
    # 轮询步长仍是 0.5 s（不改变 detect_state 次数预算）；帧差不可用 / 抓不到帧 ⇒ 照旧 detect_state
    assert 'time.sleep(0.5)' in seg
    assert "_d_now is not None and _d_now" in seg
    # 判据不变：变化后仍是 detect_state()
    assert "st = detect_state()" in seg
