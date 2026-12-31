# -*- coding: utf-8 -*-
"""`_our_loop` 步前观测与 flow 单步**共用快照**（2026-12-21 作者「先做优化」#1/#3；#4 撤回，见下）。

run48：每步固定开销 ~12s（真走路 0.25~1.0s）。实测 `_our_loop` 步前 `_stage_text()`（auto 通道）2.94s、
`find_event_boxes` 0.41s×2（flow 里又算一遍）、步末 sleep(0.4)。改：
- 步前 `_obs_begin()` + `_stage_text_from_frame(自己的帧)`（~0.3s，读不出回退旧通道）；
- `_obs_begin()` 在已 active 时**不清空** ⇒ flow_step_once 沿用同一帧（同一帧一 OCR）；
- flow 的 `_ev_boxes_ok` 复用步首算好的 `boxes`（不再跑第二遍 YOLO）；
- 步末 sleep(0.4) 不动：#4（→0.15）被 latency_lint 拦住（sleep≤0.3 ⇒ _our_loop 算热循环 ⇒ `_dismiss_panel_verified` ERROR）→ 撤回。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_obs_begin_keeps_snapshot_when_already_active(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls = {"n": 0}

    def fake_grab():
        calls["n"] += 1
        return "FRAME%d" % calls["n"]

    monkeypatch.setattr(R, "_frame_grab_uncached", fake_grab)
    R._obs_end()               # 别的用例可能留了 active 快照
    R._obs_begin()
    try:
        f1 = R._frame_grab()
        R._obs_begin()          # flow_step_once 开头再调：已 active ⇒ 不清空
        assert R._frame_grab() is f1, "已 active 时 _obs_begin 必须沿用同一帧"
        assert calls["n"] == 1
    finally:
        R._obs_end()


def test_loop_preobs_uses_own_frame_stage_text_with_fallback():
    s = _src()
    i = s.index("def _our_loop")
    j = s.index("# ---- ② 观测 ----", i)
    # 2026-12-31 晚：中间插入 obs_fb 计数/计时块 ⇒ 窗 900→1500
    seg = s[j:j + 1500]
    assert "_obs_begin()" in seg, "步前观测必须先开快照（flow 才复用）"
    assert "_stage_text_from_frame(_frm_l)" in seg, "阶段行优先用自己帧的裁剪 OCR（~0.3s）"
    assert "text = _stage_text()" in seg, "读不出要回退旧通道"


def test_flow_reuses_event_boxes_once():
    s = _src()
    assert s.count("len(_ET.find_event_boxes(frame, kind=kind)") == 0, "flow 里不许再跑第二遍 YOLO"
    assert "_ev_boxes_ok = len(boxes or []) if _area_ok_event_bt else 0" in s


def test_loop_step_sleep_shortened():
    s = _src()
    i = s.index("def _our_loop")
    j = s.index("def run_divergent_universe", i)
    body = s[i:j]
    # ★ 2026-12-31（优化 ③）：战斗中「只观察」步 0.4 → 2.5 s；其它步仍 0.4
    assert ('time.sleep(2.5 if "只观察" in (_step_out or "") else 0.4)' in body
            or "time.sleep(0.4)" in body
            ), "#4 撤：sleep≤0.3 会让 _our_loop 被判热循环（latency_lint 标 _dismiss_panel_verified）"
    assert "time.sleep(0.15)" not in body

def test_stage_text_fallback_only_when_plausible():
    """★ 2026-12-30（优化 6）：`_stage_text()` 回退只在「没读到」或「像阶段行的残串」时触发；
    选择页/站点卡这类裁区读到标题文字的界面不许再每轮回退（~2.9s 白花）。"""
    s = _src()
    i = s.index("def _our_loop")
    seg = s[i:s.index("def run_divergent_universe", i)]
    assert 'if _parse_stage(text) is None and (not text or "位面" in text or "/" in text):' in seg
