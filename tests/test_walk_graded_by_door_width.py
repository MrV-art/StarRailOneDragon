# -*- coding: utf-8 -*-
"""按门宽分级前进（作者 2026-12-13 裁决 A；2026-12-20 作者提议加密到五级）。

实测 22:11 休整区(12/13)：固定 0.5s/步时门宽 210→294px 用了 6 步、每步 20 秒
⇒ 进一个区要 5 分钟。门宽是可靠距离信号 ⇒ 远走大步、近走小步。

★ 2026-12-20（作者提议「越接近门走的时间越短」）：三级 → 五级，且**盲走分支**也用同一分级
（历史上盲走固定 0.5s：门宽 263 走 0.5s → 516，一步到门口；近门时 0.5s=2.5m 会冲过头）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
SRC = _HERE.parent / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(_HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(_HERE.parent / "src"))


def _block() -> str:
    text = SRC.read_text(encoding="utf-8")
    i = text.index("if abs(_err_d) <= _dead_d:")
    return text[i:i + 1200]


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def _step_s(width):
    from sr_od.app.div_uni.m7a_port import runner

    return runner._door_step_s(width)


def test_step_is_graded_by_width():
    b = _block()
    assert "_step_s = _door_step_s(_w_d)" in b, "门分支的步长必须走唯一实现 `_door_step_s`"
    assert "_DOOR_STEP_TIERS" in _src(), "分级表必须是唯一实现"


def test_far_door_uses_big_step():
    assert _step_s(200) == 1.0
    assert _step_s(400) == 0.7


def test_near_door_gets_shorter_and_shorter():
    # 新的「越近越短」四级（作者 2026-12-20）
    assert _step_s(520) == 0.4
    assert _step_s(520) < _step_s(400) < _step_s(200), "必须单调：越近越短"
    assert _step_s(800) == 0.25
    assert _step_s(1000) == 0.15
    assert _step_s(0) == 0.5, "没有框（width<=0）回落到旧的 0.5s"


def test_uses_single_key_channel():
    b = _block()
    assert '_send_key_raw("w", up=False)' in b and '_send_key_raw("w", up=True)' in b


def test_blind_walk_uses_same_grading():
    """盲走分支也要按门宽分级（有框才分；没框 0.5 旧默认）。"""
    s = _src()
    i = s.index("_w_bw = int(abs(_door_box[1][0] - _door_box[0][0])) if _door_box else 0")
    seg = s[i:i + 600]
    assert "_step_bw = _door_step_s(_w_bw) if _w_bw > 0 else 0.5" in seg
    assert "time.sleep(_step_bw)" in seg
    assert "time.sleep(0.5)" not in seg[:200], "盲走不许再硬编码 0.5s"
