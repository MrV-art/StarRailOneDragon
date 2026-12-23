# -*- coding: utf-8 -*-
"""2026-12-23 走过门事故的防再犯（作者「防再犯可以做」）。

事故：12:06 我 `job_kill` run59 之后隔了 ~10 秒才发 keyup；其间进程正死在 `_door_walk_step` 的
      `time.sleep(step_s)` 里（W 已按下、keyup 行还没执行）⇒ 强杀不跑 finally/atexit ⇒ W 卡住
      ≈10 s ⇒ 角色一路往前走 → **走过门**（12:06:32 帧 0111 人在大厅中央；12:30:36 帧 0112 已到
      右侧墙边、门在左边远处）。run60 从错误位置起跑 ⇒ 门态时有时无 + 盲走 3s 撞售货机 ⇒ 卡住。
防再犯：
  ① 脚本侧：`_door_walk_step` 的「按下 W → sleep → 松开 W」包 try/finally（异常路径也松 W）；
  ② 操作侧：`tools/dbg/stop_run.py` 一条命令做完「kill 跑局 → 前置游戏窗口 → KEYUP → 复查」，
     规矩写进 docs/工作规矩.md（job_kill 后同一轮就调，别在中间插别的动作）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_door_walk_step_releases_w_on_exception(monkeypatch):
    """sleep 抛异常 ⇒ 也必须把 W 松开（异常不许吞；keyup 必须发出）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list[tuple[str, bool]] = []

    def fake_key(name, up=False):
        calls.append((name, bool(up)))
        return True

    def boom(_s):
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr(R, "_send_key_raw", fake_key)
    monkeypatch.setattr(R.time, "sleep", boom)
    monkeypatch.setattr(R, "_DOOR_STEP_PREV", None, raising=False)

    try:
        R._door_walk_step(1.4, 368)
    except RuntimeError:
        pass
    else:
        raise AssertionError("sleep 的异常必须抛出来（不许吞）")
    assert calls and calls[0] == ("w", False), f"应先按下 W：{calls}"
    assert calls[-1] == ("w", True), f"异常后必须松开 W（最后一条应为 keyup）：{calls}"


def test_door_walk_step_normal_path(monkeypatch):
    """正常路径：按下 W → sleep(step_s) → 松开 W，且标定记录写进 _DOOR_STEP_PREV。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list[tuple[str, bool]] = []
    sleeps: list[float] = []
    monkeypatch.setattr(R, "_send_key_raw", lambda name, up=False: calls.append((name, bool(up))) or True)
    monkeypatch.setattr(R.time, "sleep", lambda s: sleeps.append(float(s)))
    monkeypatch.setattr(R, "_DOOR_STEP_PREV", None, raising=False)

    R._door_walk_step(1.4, 368)
    assert calls == [("w", False), ("w", True)], calls
    assert sleeps == [1.4], sleeps
    assert R._DOOR_STEP_PREV and R._DOOR_STEP_PREV["step_s"] == 1.4


def test_stop_run_tool_kills_and_releases():
    """操作侧工具存在且必须：命中 run_continuous → kill → 调 release_keys（前置+KEYUP+复查）。"""
    p = _ROOT / "tools" / "dbg" / "stop_run.py"
    assert p.is_file(), "缺 tools/dbg/stop_run.py（停跑+释放按键一条命令）"
    src = p.read_text(encoding="utf-8")
    assert "run_continuous" in src, "要能停 run_continuous"
    assert "release_keys" in src, "必须调用 release_keys（前置窗口→KEYUP→GetAsyncKeyState 复查）"
    assert ".kill()" in src, "要真的杀进程（psutil.Process.kill）"


def test_rule_documented():
    """规矩：docs/工作规矩.md 记了「job_kill 后同一轮立刻释放按键 / stop_run」这一条。"""
    src = (_ROOT / "docs" / "工作规矩.md").read_text(encoding="utf-8")
    assert "stop_run" in src, "工作规矩.md 要写 stop_run 那条防再犯"
    assert "走过门" in src
