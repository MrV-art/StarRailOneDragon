# -*- coding: utf-8 -*-
"""居中**闭环**回归：用假 getter + 假鼠标驱动唯一实现 `_rotate_feature_to_center`。

2026-12-10 实机反例（修前）：
    err=-164（门在左）→ want_px=-90 → counts=+69
    `CameraGain.counts_for_px` 的约定是「正 count ⇒ 特征左移」
    ⇒ 门被继续往左推：-164 → -240 → -465 → -862，从不收敛。

这里不另写第二个居中实现（唯一实现检查会拦），而是把真实函数跑起来：
    · getter 返回一个可被"鼠标"移动的框（模拟门在画面里的位置）
    · monkeypatch `_mouse_move_rel` 记录 counts，并按约定把框反向移动
断言：门在左时首发 count 必须为负（让门右移），且 6 轮内收敛进死区。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

WIDTH = 3840
K = 1.1          # 实测：|count| × 1.1 ≈ 特征位移像素


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


class _FakeDoor:
    """固定宽 300px 的门框，中心 x 可被"鼠标"推动。"""

    def __init__(self, center_x: float, width: int = 300, height: int = 400):
        self.cx = center_x
        self.w = width
        self.h = height
        self.counts_seen: list[int] = []

    def box(self):
        x1 = int(self.cx - self.w / 2)
        y1 = 700
        return ((x1, y1), (x1 + self.w, y1 + self.h))


@pytest.fixture()
def fake(monkeypatch):
    door = _FakeDoor(center_x=1920 - 164)      # 门中心偏左 164px
    R = _runner()

    def _fake_mouse(counts):
        door.counts_seen.append(counts)
        # 约定：正 count ⇒ 特征左移
        door.cx += -K * counts

    monkeypatch.setattr(R, "_mouse_move_rel", _fake_mouse, raising=False)
    # ★ 2026-12-18：真函数会按「当前区域」从 runtime_state.json 查实机学到的 scale ——
    #   本用例是假门，区域键必须固定成测试自己的（实机 12/20 商店留下的 scale=0.25 曾把这里毒成假失败）
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "TEST|center_sign", raising=False)
    monkeypatch.setattr(R, "_overshoot_state", lambda *a, **k: {}, raising=False)
    monkeypatch.setattr(R, "_overshoot_put", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *_: None, raising=False)
    # ★ 2026-12-30：**帧也要隔离** —— 本用例假门是按 3840 宽标定的（WIDTH=3840）。
    #   `_rotate_feature_to_center` 的 center = frame.shape[1]/2（frame 有就用它的宽度）。
    #   游戏关着时 `_frame_grab()` 会抓到别的窗口/画面（实测宽 1318）⇒ center=659 ⇒ err=+1241 ⇒
    #   首发 count 变正、不收敛 —— 失败与代码无关，是测试没隔离环境。这里固定给 None ⇒ 回退 REF_W=3840。
    monkeypatch.setattr(R, "_frame_grab", lambda: None, raising=False)
    return R, door


@pytest.fixture(autouse=True)
def _no_gain_probe(monkeypatch):
    """关掉 A7 的现场增益实测：本文件用手工设定的增益验证收敛。

    否则首次居中会先发一次 500 的探测位移，扰动假 getter 的门框位置。
    """
    from sr_od.app.div_uni.m7a_port import runner as _R

    monkeypatch.setattr(_R, "USE_GAIN_PROBE", False, raising=False)

def test_center_converges_for_left_door(fake):
    R, door = fake
    ok = R._rotate_feature_to_center(door.box, max_iters=6)
    assert ok is True, "6 轮内应当收敛进死区"
    err = door.cx - WIDTH / 2
    assert abs(err) <= 60 + 2, f"收敛后偏差仍 {err:.0f}px（死区约 60px）"


def test_first_count_pushes_door_right(fake):
    """门在左 ⇒ 首发 count 必须为负（负 count 让特征右移）。"""
    R, door = fake
    R._rotate_feature_to_center(door.box, max_iters=2)
    assert door.counts_seen, "一次都没发鼠标动作"
    assert door.counts_seen[0] < 0, f"首发 count 应为负，实际 {door.counts_seen[0]}"


def test_no_action_when_already_centered(fake):
    """已在死区内 ⇒ 不该再发任何鼠标动作（避免抖动）。"""
    R, door = fake
    door.cx = WIDTH / 2 - 20          # 偏 20px < 60px 死区
    R._rotate_feature_to_center(door.box, max_iters=3)
    assert door.counts_seen == [], f"已居中却发了动作：{door.counts_seen}"
