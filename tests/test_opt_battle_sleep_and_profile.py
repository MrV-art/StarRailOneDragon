# -*- coding: utf-8 -*-
"""2026-12-31（作者「按顺序来」）：优化 ③ 战斗中只观察 sleep 2.5 s；优化 ② loop_profile 细分计时。

③ 今天 10 局：战斗中 161 次 / 988 s / 均 6.1 s（每步还要 obs+screen_kind OCR）；战斗 50~90 s
   ⇒ 把「只观察」步的等待 0.4 → 2.5 s，观测步数压到 ~1/3，判据不变。
② 只加日志不改行为：loop_profile 新增 obs_crop / inrun / refresh / sigev 与 refresh 内部的
   rf_door / rf_f / rf_icon / rf_enemy（OD_LOOP_PROFILE=1 才写）。
"""
from __future__ import annotations

from pathlib import Path

_RUNNER = Path(__file__).resolve().parents[1] / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_battle_observe_sleep_reverted_to_0_4():
    """2026-12-31 晚：2 局数据证明只观察 2.5 s 无效（每场只 1~2 次）⇒ 回退 0.4 s。"""
    src = _RUNNER.read_text(encoding="utf-8")
    assert 'time.sleep(2.5 if "只观察"' not in src
    assert "回退 ③" in src and "time.sleep(0.4)" in src


def test_loop_profile_subtimings_present():
    src = _RUNNER.read_text(encoding="utf-8")
    for key in ('"obs_crop"', '"inrun"', '"refresh"', '"sigev"',
                '"rf_door"', '"rf_f"', '"rf_icon"', '"rf_enemy"',
                '"obs_fb"', '"obs_fb_s"', '"p_dismiss"', '"p_title"', '"p_auto"', '"p_return"'):
        assert key in src, key
