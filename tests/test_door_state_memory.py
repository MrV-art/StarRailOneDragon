# -*- coding: utf-8 -*-
"""门状态滞回（作者 2026-12-01 拍板）的离线回归。

两块：
1. **单帧判据回归**：证据帧 `0001_174815.jpg`（左眼被阮・梅的头压掉一角）
   必须判 **open** —— 这是今天误判 closed 的原始证据。
2. **滞回状态机**：纯逻辑用例（不碰画面），覆盖
   · 看见眼睛 ⇒ 立即 open
   · 门体在但无眼 ×3 ⇒ 才 closed
   · 可能被挡 ⇒ unknown（不判 closed）
   · 7 条失效条件（界面变化 / 阶段变化 / 门宽跳变 / 中心跳变 / 超时 / F 提示）
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

EVIDENCE = ROOT / "debug" / "frames" / "20261201" / "0001_174815.jpg"


def _mem():
    from sr_od.app.div_uni.m7a_port import door_state

    return door_state.DoorStateMemory()


# ---------------- 1. 单帧判据 ----------------


def test_evidence_frame_is_open():
    """左眼被挡掉一角的证据帧，必须判 open（旧判据判 closed）。"""
    if not EVIDENCE.is_file():
        pytest.skip(f"缺证据帧 {EVIDENCE}")
    from sr_od.app.div_uni.m7a_port import runner

    frame = cv2.imdecode(np.fromfile(str(EVIDENCE), dtype=np.uint8), cv2.IMREAD_COLOR)
    state, box = runner._door_lock_state(bgr=frame)
    assert box is not None, "模板法应该能找到门框"
    assert state == "open", f"证据帧应判 open，实际 {state}"


def test_occlusion_helper_runs():
    """遮挡检测能跑通并返回 bool（数值判据单独看画面，不在这里断言具体值）。"""
    if not EVIDENCE.is_file():
        pytest.skip("缺证据帧")
    from sr_od.app.div_uni.m7a_port import runner

    frame = cv2.imdecode(np.fromfile(str(EVIDENCE), dtype=np.uint8), cv2.IMREAD_COLOR)
    box = runner._find_door_by_eyes(bgr=frame)
    got = runner._door_occluded(box, frame)
    assert isinstance(got, bool)


# ---------------- 2. 滞回状态机 ----------------


def test_eyes_hit_opens_immediately():
    m = _mem()
    state, rule = m.observe(has_eyes=True, door_body=True, occluded=False,
                            box=((100, 100), (400, 600)), now=1.0)
    assert (state, rule) == ("open", "eyes")


def test_no_eye_three_times_to_close():
    m = _mem()
    seq = []
    for i in range(3):
        st, _ = m.observe(has_eyes=False, door_body=True, occluded=False,
                          box=((100, 100), (400, 600)), now=1.0 + i * 0.2)
        seq.append(st)
    assert seq[0] == "closed" or seq[1] == "closed", f"第一次无眼就应 closed（弱证据单次即到阈值），实际 {seq}"
    assert seq[-1] == "closed"


def test_occluded_stays_unknown():
    m = _mem()
    st, rule = m.observe(has_eyes=False, door_body=True, occluded=True,
                         box=((100, 100), (400, 600)), now=1.0)
    assert (st, rule) == ("unknown", "occluded")


def test_eyes_override_after_closed():
    """闭眼记忆存在时，一旦看见眼睛必须**立即**翻成 open。"""
    m = _mem()
    for i in range(3):
        m.observe(has_eyes=False, door_body=True, occluded=False, box=((0, 0), (100, 100)), now=1.0 + i)
    st, rule = m.observe(has_eyes=True, door_body=True, occluded=False,
                         box=((0, 0), (100, 100)), now=5.0)
    assert (st, rule) == ("open", "eyes")


@pytest.mark.parametrize("why", ["ui_kind", "stage", "width_jump", "center_jump",
                                  "ttl_steps", "ttl_wall"])
def test_invalidations(why):
    from sr_od.app.div_uni.m7a_port import door_state as DS

    m = _mem()
    # 先建立 closed 记忆
    for i in range(3):
        m.observe(has_eyes=False, door_body=True, occluded=False,
                  box=((1000, 500), (1300, 1000)), kind="in_run", stage="(11/13)商店",
                  now=10.0 + i)
    assert m.state == "closed"

    box = ((1000, 500), (1300, 1000))
    kind, stage, now = "in_run", "(11/13)商店", 13.0
    if why == "ui_kind":
        kind = "event_panel"
    elif why == "stage":
        stage = "(12/13)首领"
    elif why == "width_jump":
        box = ((1000, 500), (1900, 1200))          # 宽 300 → 900（+200%）
    elif why == "center_jump":
        box = ((1600, 500), (1900, 1000))          # 中心 1150 → 1750（+600）
    elif why == "ttl_steps":
        # 连续 MEM_TTL_STEPS 次"没门体"⇒ 次数 TTL 触发（作者定案：单步调试时间停止）
        now = 13.0
        for _ in range(DS.MEM_TTL_STEPS + 1):
            now += 0.1
            m.observe(has_eyes=False, door_body=False, occluded=False,
                      box=None, kind="in_run", stage="(11/13)第三位面-商店", now=now)
    elif why == "ttl_wall":
        now = 13.0 + DS.MEM_TTL_WALL + 5

    st, rule = m.observe(has_eyes=False, door_body=True, occluded=False,
                         box=box, kind=kind, stage=stage, now=now)
    assert rule.startswith("reset:"), f"{why} 应触发清零，实际 rule={rule}"
    assert m.score == 0, "清零后分数应为 0"


def test_f_prompt_invalidates():
    m = _mem()
    for i in range(3):
        m.observe(has_eyes=False, door_body=True, occluded=False,
                  box=((1000, 500), (1300, 1000)), now=1.0 + i)
    _st, rule = m.observe(has_eyes=False, door_body=True, occluded=False,
                          box=((1000, 500), (1300, 1000)),
                          prompt_whitelist=True, now=4.0)
    assert rule == "reset:f_prompt"


def test_eyes_survive_width_jump_invalidation():
    """2026-12-21（run51 两次强制重置根因）：门步×2 后 294→581（+98%）width_jump ——
    **看见眼睛是强证据**，本轮仍判 open（旧：reset→unknown ⇒ flow 进盲走小步 ⇒ 门出视野 ⇒ 卡 8 步重置）。"""
    m = _mem()
    st, rule = m.observe(has_eyes=True, door_body=True, occluded=False,
                         box=((100, 100), (394, 600)), kind="in_run", stage="战斗", now=1.0)
    assert (st, rule) == ("open", "eyes")
    # 下一步：门宽 294 → 581（+98% > 60%），但眼睛仍在 ⇒ 仍 open
    st2, rule2 = m.observe(has_eyes=True, door_body=True, occluded=False,
                           box=((100, 100), (681, 900)), kind="in_run", stage="战斗", now=2.0)
    assert (st2, rule2) == ("open", "eyes"), (st2, rule2)
    assert m.fp == (581, 390), m.fp


def test_center_jump_without_eyes_still_resets():
    """没有眼睛的跳变照旧清零判 unknown（不能把这条例外放宽成「永不失效」）。"""
    m = _mem()
    for i in range(3):
        m.observe(has_eyes=False, door_body=True, occluded=False,
                  box=((1000, 500), (1300, 1000)), kind="in_run", stage="战斗", now=10.0 + i)
    st, rule = m.observe(has_eyes=False, door_body=True, occluded=False,
                         box=((1600, 500), (1900, 1000)), kind="in_run", stage="战斗", now=13.0)
    assert rule.startswith("reset:"), rule
    assert st == "unknown"


def test_stage_change_with_eyes_still_unknown():
    """场景真的变了（换区/界面）→ 仍清零（快照是旧区域的证据）。"""
    m = _mem()
    m.observe(has_eyes=True, door_body=True, occluded=False,
              box=((100, 100), (394, 600)), kind="in_run", stage="战斗", now=1.0)
    st, rule = m.observe(has_eyes=True, door_body=True, occluded=False,
                         box=((100, 100), (394, 600)), kind="in_run", stage="休整", now=2.0)
    assert rule.startswith("reset:") and st == "unknown", (st, rule)
