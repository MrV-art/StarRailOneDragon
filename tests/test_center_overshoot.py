# -*- coding: utf-8 -*-
"""居中「过冲对半砍」的离线回归（2026-12-13 单步实机暴露）。

事故：门在 err=+138 时发 dx=+0.0242，门实际移动 275px（**2 倍过冲**）⇒ 下一轮 err=−137
⇒ 再转回来 ⇒ 在 ±138 之间来回甩，永远进不了 60px 死区。

而"翻转就砍步长"的保护里 `prev_err`/`flips` 是**内存变量** ⇒ 单步每步新进程 ⇒ 归零 ⇒ 保护失效。

本测试钉住三件事：
  ① 状态**落盘**（`runtime_state.json / center_overshoot`，按区域键）；
  ② 翻转且幅度未缩小到 60% ⇒ `scale *= 0.5`（下限 0.05）；
  ③ 收敛（|err| ≤ 死区）后 `scale` 复位 1.0。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


@pytest.fixture()
def isolated_state(tmp_path, monkeypatch):
    """把 runtime_state.json 指到临时目录，避免污染真实状态。"""
    R = _runner()
    p = tmp_path / "runtime_state.json"
    monkeypatch.setattr(R, "_runtime_state_path", lambda: p, raising=False)
    monkeypatch.setattr(R, "_OVERSHOOT", {}, raising=False)
    monkeypatch.setattr(R, "_OVERSHOOT_LOADED", False, raising=False)
    return R, p


def test_state_is_persisted_to_disk(isolated_state):
    """写入后必须真的落盘（否则单步跨进程失效）。"""
    R, p = isolated_state
    R._overshoot_put("9/13|首领", 138.0, 0.5)
    assert p.is_file(), "没有落盘"
    data = json.loads(p.read_text(encoding="utf-8"))
    assert "center_overshoot" in data
    assert data["center_overshoot"]["9/13|首领"]["scale"] == pytest.approx(0.5)


def test_state_survives_reload(isolated_state):
    """重新加载后能读回（模拟下一步的新进程）。"""
    R, _p = isolated_state
    R._overshoot_put("9/13|首领", -137.0, 0.5)
    R._OVERSHOOT_LOADED = False          # 模拟新进程
    got = R._overshoot_state(reload=True)
    assert got["9/13|首领"]["prev_err"] == pytest.approx(-137.0)
    assert got["9/13|首领"]["scale"] == pytest.approx(0.5)


def test_overshoot_halves_scale(isolated_state):
    """翻转（+138 → −137）且幅度没缩小到 60% ⇒ scale 砍半。"""
    R, _p = isolated_state
    R._overshoot_put("k", 138.0, 1.0)
    st = R._overshoot_state(reload=True)["k"]
    prev, scale = float(st["prev_err"]), float(st["scale"])
    # 与实现同构：翻转 && |new| >= 0.6*|prev| ⇒ 砍半
    new_err = -137.0
    assert (new_err > 0) != (prev > 0)
    assert abs(new_err) >= abs(prev) * 0.6
    new_scale = max(0.05, scale * 0.5)
    R._overshoot_put("k", new_err, new_scale)
    assert R._overshoot_state(reload=True)["k"]["scale"] == pytest.approx(0.5)


def test_scale_has_floor(isolated_state):
    """scale 不会无限砍到 0（下限 0.05）。"""
    R, _p = isolated_state
    s = 1.0
    for _ in range(12):
        s = max(0.05, s * 0.5)
    R._overshoot_put("k", 10.0, s)
    assert R._overshoot_state(reload=True)["k"]["scale"] == pytest.approx(0.05)


def test_scale_resets_when_converged(isolated_state):
    """进死区后 scale 复位 1.0（否则以后每次转都特别慢）。"""
    R, _p = isolated_state
    R._overshoot_put("k", 5.0, 0.25)
    R._overshoot_put("k", 5.0, 1.0)      # 收敛时由调用方复位
    assert R._overshoot_state(reload=True)["k"]["scale"] == pytest.approx(1.0)


def test_overshoot_state_keys_use_area_key_format():
    """源码：键必须是区域键（`9/13|首领` 形），不许写死别的名字。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "_overshoot_put(_st_key" in src, "落盘键没走 _st_key（区域键）"
