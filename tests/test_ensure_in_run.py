# -*- coding: utf-8 -*-
"""`ensure_in_run()` 恢复链的离线用例（作者 2026-12-01 要求"完善恢复链"）。

实机两次踩到的问题：
  · `kicked`（顶号弹窗）⇒ 一趟 `_reset_position_closed()` 只走到 `login` 就返回（5.8s）；
  · 得再跑一趟才 `login → … → in_run`（29.6s）。

所以恢复入口必须是**往返循环**，并且：
  · 已经在局内 ⇒ 不再重置（别乱动现场）
  · 每轮都走既有 `_reset_position_closed()`（唯一实现）
  · 轮次用尽仍没到局内 ⇒ 返回 False（**不谎报成功**）
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture()
def runner_mod(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    return R


def _fake(monkeypatch, R, states, reset_results):
    """把 `_screen_kind` / `_reset_position_closed` 换成脚本化序列。"""
    seq = list(states)
    resets = list(reset_results)

    def fake_kind(*_a, **_k):
        return seq[0] if len(seq) == 1 else seq.pop(0)

    def fake_reset(*_a, **_k):
        if resets:
            return resets.pop(0)
        return True, "ok"

    monkeypatch.setattr(R, "_screen_kind", fake_kind)
    monkeypatch.setattr(R, "_reset_position_closed", fake_reset)


def test_already_in_run_does_not_reset(runner_mod, monkeypatch):
    R = runner_mod
    calls = {"n": 0}

    def fake_reset(*_a, **_k):
        calls["n"] += 1
        return True, "ok"

    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run")
    monkeypatch.setattr(R, "_reset_position_closed", fake_reset)
    ok, detail = R.ensure_in_run()
    assert ok is True
    assert calls["n"] == 0, "已在局内却调用了重置 ⇒ 会乱动现场"
    assert "无需恢复" in detail


def test_two_rounds_kicked_then_login_then_in_run(runner_mod, monkeypatch):
    """实机真实轨迹：kicked →（一轮）→ login →（二轮）→ in_run。"""
    R = runner_mod
    # 每轮开头读一次、结尾读一次
    seq = ["kicked", "login", "login", "in_run"]

    def fake_kind(*_a, **_k):
        return seq.pop(0) if seq else "in_run"

    n = {"reset": 0}

    def fake_reset(*_a, **_k):
        n["reset"] += 1
        return True, "ok"

    monkeypatch.setattr(R, "_screen_kind", fake_kind)
    monkeypatch.setattr(R, "_reset_position_closed", fake_reset)
    ok, detail = R.ensure_in_run(max_rounds=3)
    assert ok is True
    assert n["reset"] == 2, f"应该重置 2 次，实际 {n['reset']}"
    assert "kicked→login" in detail and "login→in_run" in detail


def test_rounds_exhausted_returns_false(runner_mod, monkeypatch):
    """轮次用尽仍在 unknown ⇒ 必须返回 False（不许谎报成功）。"""
    R = runner_mod
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "unknown")
    monkeypatch.setattr(R, "_reset_position_closed", lambda *a, **k: (True, "ok"))
    ok, detail = R.ensure_in_run(max_rounds=2)
    assert ok is False
    assert "用尽" in detail


def test_reset_exception_is_reported_not_swallowed(runner_mod, monkeypatch):
    R = runner_mod
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "login")

    def boom(*_a, **_k):
        raise RuntimeError("模拟重置崩溃")

    monkeypatch.setattr(R, "_reset_position_closed", boom)
    ok, detail = R.ensure_in_run()
    assert ok is False
    assert "RuntimeError" in detail
