# -*- coding: utf-8 -*-
"""按门宽分级前进（作者 2026-12-13 裁决 A；2026-12-20 加密到五级；2026-12-21 加 ≥1200→0.10 + 标定日志）。

实测 22:11 休整区(12/13)：固定 0.5s/步时门宽 210→294px 用了 6 步、每步 20 秒
⇒ 进一个区要 5 分钟。门宽是可靠距离信号 ⇒ 远走大步、近走小步。

★ 2026-12-20（作者「越接近门走的时间越短」）：三级 → 五级，且**盲走分支**也用同一分级。
★ 2026-12-21（作者「一起吧」B）：再加 ≥1200→0.10；走步抽成唯一实现 `_door_walk_step(step_s, w_before)`
  —— 它打一行标定 `门步标定：配置 W x.xx s 实按 y.yy s｜门宽 before → after`（帧实测：0.2s 有时 725→726
  不动、有时 726→1281，sleep 时长≠实际位移，要数据来标定）。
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
    # 2026-12-31：中间插入「走门被挡（门宽连续 2 步不变 ⇒ 侧移绕开）」块（~1.5k 字）⇒ 窗 900→2200
    return text[i:i + 2200]


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def _step_s(width):
    from sr_od.app.div_uni.m7a_port import runner

    return runner._door_step_s(width)


def test_step_is_graded_by_width():
    b = _block()
    assert "_step_s = _door_step_s(_w_d)" in b, "门分支的步长必须走唯一实现 `_door_step_s`"
    assert "_door_walk_step(_step_s, _w_d)" in b, "门分支走步必须走 `_door_walk_step`（唯一实现 + 标定日志）"
    assert "_DOOR_STEP_TIERS" in _src(), "分级表必须是唯一实现"


def test_far_door_uses_big_step():
    # 2026-12-21：按住时长实测（0.02s 就动、位移∝时长）后全线×2（走路 12s/步 → 步数减半）
    assert _step_s(200) == 2.0
    assert _step_s(400) == 1.4


def test_near_door_gets_shorter_and_shorter():
    assert _step_s(520) == 0.8
    assert _step_s(520) < _step_s(400) < _step_s(200), "必须单调：越近越短"
    assert _step_s(800) == 0.5
    assert _step_s(1000) == 0.3
    assert _step_s(1300) == 0.15, "最近一档（≥1200）"
    assert _step_s(0) == 0.5, "没有框（width<=0）回落到旧的 0.5s"


def test_walk_step_has_calibration_log():
    s = _src()
    i = s.index("def _door_walk_step")
    seg = s[i:i + 1400]
    assert '_send_key_raw("w", up=False)' in seg and '_send_key_raw("w", up=True)' in seg
    assert "time.sleep(step_s)" in seg
    assert "门步标定" in seg, "每步必须打标定日志（实按时长 + 门宽 before→after）"


def test_blind_walk_uses_same_grading():
    """盲走分支也要按门宽分级（有框才分；没框 0.5 旧默认），并走同一 `_door_walk_step`。"""
    s = _src()
    i = s.index("_step_bw = _door_step_s(_w_bw) if _w_bw > 0 else 0.5")
    seg = s[i:i + 1400]   # 2026-12-30 裁 B：中间插入「左右交替侧移 0.35s」+ 注释
    assert "_door_walk_step(_step_bw, _w_bw)" in seg
    assert "time.sleep(0.5)" not in seg[:300], "盲走不许再硬编码 0.5s"

def test_calibration_after_uses_next_before():
    """#2（2026-12-21）：after 不在松键瞬间重测（位移还没发生），用下一步的 before 当上一步 after。"""
    src = _src()
    i = src.index("def _door_walk_step")
    seg = src[i:i + 1200]
    assert "_DOOR_STEP_PREV" in seg and "after=本步 before" in seg
    assert "bgr=_frame_grab()" not in seg, "不许再在松键瞬间抓帧重测门宽（run48：测不到位移）"
    r = src.index("def _reset_position_closed")
    assert "_DOOR_STEP_PREV = None" in src[r:r + 600], "重置后要清掉上一步标定（跨区域不串）"
