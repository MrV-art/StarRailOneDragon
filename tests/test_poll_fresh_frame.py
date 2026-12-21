# -*- coding: utf-8 -*-
"""轮询必须看新帧（2026-12-21 作者裁 C）：重置循环 / 入口收尾 / 入口 unknown 等待 / 入口线程轮询。

run44/45 根因：`_reset_position_closed` 的 while 里 `kind = _screen_kind()` 读 `_OBS` 快照帧；
ESC 只在动作钩子里作废一次 ⇒ 之后每轮 poll 读同一张「ESC 后 0.1s 的淡入帧」(in_run)
⇒ 2s 判「没反应」⇒ 重发 ESC（toggle）把刚开的面板关掉 ⇒「pause 等 3s 未就绪」/「ESC 3 次没反应」。
实测：同一步内 7 次 `_screen_kind()` 全 in_run（1.91s）；`_obs_invalidate()` 一次后立刻 pause。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_reset_loop_invalidates_before_reading_kind():
    s = _src()
    i = s.index("def _reset_position_closed")
    j = s.index("        kind = _screen_kind()", i)
    seg = s[max(i, j - 900):j]
    assert "_obs_invalidate()" in seg, "重置循环每轮读 kind 前必须 `_obs_invalidate()`（否则一直读同一帧）"


def test_entry_poll_loops_invalidate():
    s = _src()
    for anchor in ("while time.monotonic() < deadline:", "while _screen_kind() == \"unknown\" and _waited < 15.0:",
                   "while _th.is_alive() and time.monotonic() < _deadline:"):
        i = s.index(anchor)
        seg = s[i:i + 400]
        assert "_obs_invalidate()" in seg, "入口轮询也必须在读 kind 前作废快照：" + anchor


def test_esc_retry_threshold_is_3s():
    s = _src()
    assert ">= 3.0:" in s[s.index("def _reset_position_closed"):s.index("def _reset_position_closed") + 12000]
    assert ">= 2.0:" not in s[s.index("def _reset_position_closed"):s.index("def _reset_position_closed") + 12000], \
        "ESC 没反应重发阈值已从 2.0 放宽到 3.0（实测 ESC→可读 1.2~1.9s）"
