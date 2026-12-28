# -*- coding: utf-8 -*-
r"""选择页「点确认无效」→ 动作级持续存证（2026-12-28 作者）。

背景（作者：「我们不是一直有截图持续记录的功能吗，这次为什么没抓到，你把它完善一下」）：
  现有持续记录 `evidence.record` / `frame_watch.observe` 只在 `flow_step_once` 每步开头调一次
  （4K 环形 1 万帧 + index.jsonl + debug/sim_watch.jsonl）。但选择页的 点卡 / 确认 / 重试 都在
  **一个 step 内部** ⇒ 12-28 卡住那 100 秒只有步首 2 帧（0148/0149）、中间 6 次点击没有帧，
  事后定不了因。本次把 ui_flow 的关键动作接进同一套持续存证：
  · `_evidence_action(action, frame, extra)` → `evidence.record(kind="action")` + `frame_watch.observe`；
  · `_choice_confirm_diag`：每次点「确认/确定」前后各一帧（带 前台窗口 / 点击坐标 / 白框 OCR）→ 走 evidence；
  · 选择页点卡、站点页点卡、选择页 `_fail_snap` 也各记一条 kind="action"。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_evidence_action_writes_evidence_and_watch(tmp_path, monkeypatch):
    """_evidence_action：写 evidence（4K 环形 + index.jsonl，kind=action）并喂 frame_watch。"""
    from sr_od.app.div_uni.m7a_port import evidence, frame_watch, ui_flow as UF

    img = np.zeros((60, 80, 3), dtype=np.uint8)
    seen = []
    monkeypatch.setattr(evidence, "FRAMES", tmp_path / "frames")
    monkeypatch.setattr(evidence, "KEEP", tmp_path / "frames" / "_keep")
    monkeypatch.setattr(frame_watch, "observe", lambda frame, flow_seq=0, tag="": seen.append(tag))

    UF._evidence_action("choice:click_card", frame=img, extra={"idx": 1})
    evidence.flush()      # ★ 2026-12-28：写盘在后台线程 → 读文件前先 flush

    assert seen == ["action:choice:click_card"], "动作帧必须也喂给 frame_watch（监控按动作计数）"
    day_dirs = [d for d in (tmp_path / "frames").iterdir() if d.is_dir()]
    assert len(day_dirs) == 1
    assert len(list(day_dirs[0].glob("*.jpg"))) == 1, "evidence 应落一帧 4K jpg"
    lines = (day_dirs[0] / "index.jsonl").read_text(encoding="utf-8").splitlines()
    assert any('"kind": "action"' in ln and '"action": "choice:click_card"' in ln
               and '"idx": 1' in ln for ln in lines), lines


def test_confirm_diag_goes_into_evidence(monkeypatch, caplog):
    """_choice_confirm_diag：把一帧 + 前台窗口 + 点击坐标 + 白框 OCR 结果写进 evidence（kind=action）。"""
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    img = np.zeros((60, 80, 3), dtype=np.uint8)
    monkeypatch.setattr(DU, "screenshot", lambda: img)
    monkeypatch.setattr(CH, "white_frame_page", lambda bgr: True)
    monkeypatch.setattr(CH, "selected_card_index", lambda bgr: 0)
    monkeypatch.setattr(CH, "selected_index", lambda bgr: 0)
    calls = []
    monkeypatch.setattr(UF, "_evidence_action",
                        lambda action, frame=None, **k: calls.append((action, k.get("extra") or {})))

    with caplog.at_level("INFO"):
        UF._choice_confirm_diag("before_click", hit=(3380, 1914), label="确认")

    assert len(calls) == 1 and calls[0][0] == "confirm_before_click"
    ex = calls[0][1]
    assert ex["button"] == "确认" and ex["hit"] == [3380, 1914]
    assert ex["白框页"] is True and ex["白框选中"] == 0
    assert "fg=" in ex["fg"]
    msg = "\n".join(r.message for r in caplog.records)
    assert "[确认诊断] before_click button=确认" in msg and "(3380, 1914)" in msg and "fg=" in msg


def test_fg_window_info_shape():
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    assert UF._fg_window_info().startswith("fg=")


def test_ui_flow_actions_wired_to_evidence():
    """接线：确认/确定 前后各一次诊断（走 evidence）；点卡 / 站点点卡 / fail_snap 都有 action 存证。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py").read_text(encoding="utf-8")
    i_diag = src.index('_diag = name in ("确认", "确定")')
    i_before = src.index('_choice_confirm_diag("before_click"')
    i_click = src.index("DU.click_phys(int(hit[0]), int(hit[1]), settle=1.8)")
    i_after = src.index('_choice_confirm_diag("after_click"')
    assert i_diag < i_before < i_click < i_after
    assert '_evidence_action("choice:click_card"' in src
    assert '_evidence_action("station:click_card"' in src
    assert '_evidence_action("choice:" + tag, frame=_fp)' in src
    assert '_choice_confirm_diag("before_confirm_point"' in src
