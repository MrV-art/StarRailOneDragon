# -*- coding: utf-8 -*-
"""A7 回归：现场实测转向增益（从旧路径 measure_turn_gain 搬来的做法）。

2026-11-09 作者问「既然识别到门，为什么还会从旁边插肩而过？」——
根因之一是增益写死/不一致（off/2.4 vs off/1.2），以为对准其实偏着。
对策：本进程首次居中时**现场实测一次**（发固定位移 → 量目标移动多少像素）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _probe():
    from sr_od.app.div_uni.m7a_port import camera_probe

    return camera_probe


def test_probe_returns_expected_gain():
    """门框按鼠标位移线性移动 ⇒ probe 应算出 px/count。"""
    P = _probe()
    state = {"x": 1000.0}

    def getter():
        return state["x"]

    def move_rel(c):
        state["x"] += 0.5 * c          # 0.5 px per count

    g = P.probe_gain(getter, move_rel, probe_count=500, settle=0.0)
    assert g == pytest.approx(0.5, abs=0.02), f"实测增益 {g}"


def test_probe_returns_none_when_target_missing():
    P = _probe()
    assert P.probe_gain(lambda: None, lambda c: None, settle=0.0) is None

    state = {"n": 0}

    def getter():
        state["n"] += 1
        return 100.0 if state["n"] == 1 else None   # 第一次可见，第二次丢了

    assert P.probe_gain(getter, lambda c: None, settle=0.0) is None


def test_probe_rejects_tiny_movement():
    """位移太小 ⇒ 判不可信（旧路径阈值 0.05）。"""
    P = _probe()
    state = {"x": 500.0}

    def getter():
        return state["x"]

    def move(c):
        state["x"] += 0.001 * c        # 几乎不动

    assert P.probe_gain(getter, move, probe_count=500, settle=0.0) is None


def test_probe_only_returns_magnitude():
    """只返回幅度（方向由调用方决定）—— 往负方向移动也要返回正值。"""
    P = _probe()
    state = {"x": 1000.0}

    def getter():
        return state["x"]

    def move(c):
        state["x"] -= 0.6 * c

    g = P.probe_gain(getter, move, probe_count=500, settle=0.0)
    assert g is not None and g > 0


def test_runner_has_switch_and_probes_once():
    """结构闸门：必须有 USE_GAIN_PROBE 开关，且每进程只测一次（_probed 标记）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "USE_GAIN_PROBE" in src
    assert "_probed" in src
    assert "probe_gain" in src
    start = src.index("def _rotate_feature_to_center")
    end = src.index("def ", start + 10)
    block = src[start:end]
    assert "probe_gain" in block, "实测必须在居中入口里"
    i_probe = block.index("probe_gain")
    i_gain = block.index("gain_obj = _camera_gain()")
    assert i_gain < i_probe, "必须先拿到 gain_obj 再实测"


def _sim(gain_value: float, err0: float = -1103.0, width: int = 3840,
         dead: float = 60.0, k: float = 0.5, max_steps: int = 8):
    """模拟居中：返回 (步数, 每步偏差序列)。k = 1 count 让目标移动多少 px。"""
    from sr_od.app.div_uni.m7a_port.camera_calib import CameraGain

    gain = CameraGain(gain=gain_value)
    err = err0
    seq = [err]
    steps = 0

    def ratio_of(e: float) -> float:
        r = abs(e) / width
        if r > 0.50:
            return 1.00
        if r > 0.20:
            return 0.90
        if r > 0.05:
            return 0.75
        return 0.55

    while abs(err) > dead and steps < max_steps:
        steps += 1
        want = max(-0.25 * width, min(0.25 * width, -err * ratio_of(err)))
        counts = gain.counts_for_px(want)
        err = err + (-k * counts)
        seq.append(err)
    return steps, seq


def test_correct_gain_converges_without_overshoot():
    """增益正确（A7 实测出来的值）⇒ 单调收敛、不过冲、≤3 步。

    注意（诚实结论）：分级比例本身决定了做不到"1 步到位" —— 死区 60px 时
    |err| 大致要经历 100% → 90% → 55% 三档，所以 3 步是**结构性下限**，
    A7 的收益不是"更少步数"，而是**每一步幅度可预测、不过冲**（见下一个用例）。
    """
    steps, seq = _sim(gain_value=2.0)
    assert abs(seq[-1]) <= 60, f"未收敛：{seq}"
    assert steps <= 3, f"应 ≤3 步，实际 {steps}：{seq}"
    # 单调（不出现变号过冲）
    for a, b in zip(seq, seq[1:]):
        assert abs(b) <= abs(a) + 1e-6, f"出现过冲：{seq}"


def test_wrong_gain_overshoots_and_probe_fixes_it():
    """增益偏大 10 倍（换分辨率/DPI 时会这样）⇒ 过冲/震荡；实测出真值后恢复正常。

    这就是 A7 的真实收益：**鲁棒性**（环境变了不至于来回甩头）。
    """
    steps_bad, seq_bad = _sim(gain_value=20.0)
    assert max(abs(v) for v in seq_bad[1:]) > abs(seq_bad[0]), (
        f"增益偏大时应出现过冲，实际序列 {seq_bad}")
    steps_good, seq_good = _sim(gain_value=2.0)   # = probe 实测出来的真值
    assert steps_good < steps_bad, f"标定后步数应更少：{steps_good} vs {steps_bad}"
    assert abs(seq_good[-1]) <= 60
