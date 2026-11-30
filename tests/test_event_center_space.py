# -*- coding: utf-8 -*-
"""事件居中：**只允许一个实现**（作者 2026-11-30 裁定 A）+ 居中失败不许走。

历史事故（r117/r118）：
  · `_rotate_feature_to_center(getter, ...)` 本来就是"目标由形参注入"的居中机器；
  · 我另写了 `_center_on_candidate()`（开环角度），**符号写反** ⇒ 候选 1496→781，越转越远；
  · 更糟：`_interact_event` 里"居中失败也继续走近" ⇒ 朝错误方向按 W 走 18 秒 ⇒ 与事件擦肩而过。

本用例锁死三件事：
  1. 不存在第二个居中函数（`_center_on_candidate` 必须已删除）；
  2. 事件居中走的是唯一的 `_rotate_feature_to_center`，且 getter 返回**当前帧空间**的框；
  3. 居中失败 ⇒ 不走近，直接返回 "BEHIND"（交给上层重置）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))


def test_no_second_centering_function():
    """闸门 L10 的运行时兜底：不许再出现第二个居中实现。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    assert not hasattr(R, "_center_on_candidate"), "又出现了第二个居中函数（应当复用 _rotate_feature_to_center）"


@pytest.fixture()
def patched(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"rotate": 0, "walk": 0, "box0": None, "getter_box": None}

    monkeypatch.setattr(R, "_frame_grab", lambda: np.zeros((2160, 3840, 3), dtype=np.uint8))
    monkeypatch.setattr(R, "_interact_candidates_sorted",
                        lambda self: [((700, 300), (796, 500))])   # 1920 空间
    # ★ 2026-11-30：居中 getter 现在**只用稳定检测**（外壳/模板），YOLO 框不参与
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    monkeypatch.setattr(ET, "find_event_boxes",
                        lambda bgr, **kw: [((700, 300), (796, 500))])

    def _fake_rotate(getter, tol_ratio=0.02, max_iters=12, label="", box0=None, **kw):
        calls["rotate"] += 1
        calls["box0"] = box0
        calls["getter_box"] = getter()
        return False                                            # 故意"居中失败"

    monkeypatch.setattr(R, "_rotate_feature_to_center", _fake_rotate)

    def _fake_walk(sec=18.0):
        calls["walk"] += 1
        return "timeout"

    monkeypatch.setattr(R, "_approach_door_until_f", _fake_walk)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None)
    return R, calls


def test_center_reuses_single_machine_and_scales_box(patched):
    R, calls = patched
    R._interact_event(None, ((700, 300), (796, 500)))
    assert calls["rotate"] == 1, "必须走唯一的 _rotate_feature_to_center"
    # 1920 空间的框 -> 4K 帧空间（×2）
    (x1, y1), (x2, y2) = calls["box0"]
    assert (x1, x2) == (1400, 1592), f"box0 没换算到帧空间：{calls['box0']}"
    g = calls["getter_box"]
    assert g is not None and g[0][0] >= 1000, f"getter 也要返回帧空间（实际 {g}）"


def test_center_failure_does_not_walk(patched):
    R, calls = patched
    res = R._interact_event(None, ((700, 300), (796, 500)))
    assert res == "BEHIND", f"居中失败应当交给上层重置，实际返回 {res!r}"
    assert calls["walk"] == 0, "居中失败却还走近（r118 的 bug）"
