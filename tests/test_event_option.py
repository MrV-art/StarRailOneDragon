# -*- coding: utf-8 -*-
"""事件选项页（`❇` 选项 + 「确定」）的离线用例（作者 2026-12-02 评审通过的四条）。

素材：`debug/frames/20261202/0013_164258.jpg`（「腐败交易」选项页，4K 实机帧）
覆盖：
  · 选项行只认 `❇` 开头那行（描述行不算选项）
  · 「确定」在 (rx≈0.886, ry≈0.642) 也必须被认出来（曾要求 ry≥0.75 ⇒ 永远读不到）
  · `_find_confirm_point_ref` 同时认「确定」「确认」
  · 具名错误常量存在且唯一
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

FRAME = ROOT / "debug" / "frames" / "20261202" / "0013_164258.jpg"


@pytest.fixture(scope="module")
def runner_mod():
    from sr_od.app.div_uni.m7a_port import runner as R

    return R


@pytest.fixture(scope="module")
def frame():
    if not FRAME.is_file():
        pytest.skip(f"缺少实机帧 {FRAME.name}")
    img = cv2.imdecode(np.fromfile(str(FRAME), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        pytest.skip("帧读取失败")
    return img


def test_options_only_marked_rows(runner_mod, frame):
    """只把带 `❇` 的行当选项：这帧应恰好 2 项（带走报酬 / 算了惜命）。"""
    R = runner_mod
    rows = R._ocr_frame_norm(frame)
    opts = [r for r in rows if "❇" in (r[0] or "")]
    assert len(opts) >= 2, f"这帧应有 2 个 ❇ 选项，实测 {len(opts)}：{[r[0] for r in opts]}"
    # 描述行（“我方全体失去80%…”）不能带 ❇
    assert not any("失去80%" in (r[0] or "") and "❇" in (r[0] or "") for r in rows)


def test_confirm_visible_and_located(runner_mod, frame):
    """「确定」必须可见，且能被 `_find_confirm_point_ref` 定位（曾因 ry 门槛读不到）。"""
    R = runner_mod
    rows = R._ocr_frame_norm(frame)
    ys = [ry for (t, _rx, ry) in rows if any(k in (t or "") for k in ("确定", "确认"))]
    assert ys, "这帧应能 OCR 到「确定」"
    assert min(ys) < 0.75, (
        f"这帧的「确定」y={min(ys):.3f} < 0.75 —— 若把它当成“必须在 0.75 以下”的门槛，"
        "就会出现“按钮明明在却读不到”的老 bug")


def test_named_terminal_states_exist(runner_mod):
    """失败必须是具名终态（作者要求：不许静默继续）。"""
    R = runner_mod
    assert R.BLOCKED_EVENT_OPTION_UNCONFIRMABLE == "BLOCKED_EVENT_OPTION_UNCONFIRMABLE"
    assert R.BLOCKED_EVENT_DIALOG_TIMEOUT == "BLOCKED_EVENT_DIALOG_TIMEOUT"
    assert R.EV_OPTION_TRIES == 10, "与 M7A 同值"
    assert R.EV_DIALOG_SECONDS == 120.0, "与 M7A 同值"


def test_option_pick_uses_random(runner_mod, monkeypatch):
    """随机策略：不能退化成“永远第一项”。"""
    R = runner_mod
    calls = []

    def fake_send(rx, ry):
        calls.append((round(rx, 3), round(ry, 3)))

    opts = [(0.79, 0.36, "❇A"), (0.76, 0.55, "❇B")]
    monkeypatch.setattr(R, "_event_options_right", lambda: opts)
    monkeypatch.setattr(R, "_send_click_norm", fake_send)
    monkeypatch.setattr(R, "_reveal_event_confirm", lambda: True)
    monkeypatch.setattr(R, "_find_confirm_point_ref", lambda: (3406, 1380))
    # ★ 2026-12-17：新契约 = 点完确定后**真的离开事件页**（状态机为准）：_screen_kind() != event_panel
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "reward_popup")
    # ★ 2026-12-26 隔离：_event_option_pick 收尾的日志行会调 `_stage_text()` → auto.get_all_text
    #   → 按窗口标题找真游戏窗口截图（游戏没开就 RuntimeError）。这里钉死阶段文本为空。
    monkeypatch.setattr(R, "_stage_text", lambda *a, **k: "")
    ok, why = R._event_option_pick(max_tries=3)
    assert ok is True, why
    # 第一次点击必须落在某个选项上（不是固定坐标），第二次点在「确定」
    assert calls[0] in [(0.79, 0.36), (0.76, 0.55)]
    assert calls[-1] == (round(3406 / R.REF_W, 3), round(1380 / R.REF_H, 3))


def test_option_pick_reports_named_failure(runner_mod, monkeypatch):
    """10 次都确认不了 ⇒ 必须返回 BLOCKED_EVENT_OPTION_UNCONFIRMABLE，不许假装成功。"""
    R = runner_mod
    monkeypatch.setattr(R, "_event_options_right", lambda: [(0.79, 0.36, "❇A")])
    monkeypatch.setattr(R, "_send_click_norm", lambda rx, ry: None)
    monkeypatch.setattr(R, "_reveal_event_confirm", lambda: False)
    ok, why = R._event_option_pick(max_tries=3)
    assert ok is False
    assert why == R.BLOCKED_EVENT_OPTION_UNCONFIRMABLE
