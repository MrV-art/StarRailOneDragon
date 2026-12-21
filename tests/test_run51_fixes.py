# -*- coding: utf-8 -*-
"""2026-12-21（作者「一起做吧」）：run51 两处问题的修。

问题1：近/斜角门 `_door_lock_state`=None ⇒ 被当无门 ⇒ 走位 3s 带走 ⇒ 卡 8 步强制重置。
  A：`_door_lock_state` 第三条判据 —— 提示带（PROMPT_BAND_CROP）读到「随意门」⇒ open（box=None）
  B：`door_state.observe` 看见眼睛＝强证据，跳变类失效不清 open（见 test_door_state_memory）
  flow：open 但无框 ⇒ 读提示按 F / 读不到就原地不动
问题2：站点选择 sleep 1.2 + 单次 `_screen_kind` ⇒ 2~5s 才切区时假失败 → 改轮询 4s。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_door_lock_state_third_leg_prompt_band(monkeypatch):
    """眼睛/粉体都失手时，提示带读到「随意门」⇒ open（box=None）。"""
    import numpy as np

    R = _R()
    monkeypatch.setattr(R, "_find_door_by_eyes", lambda **k: None)
    monkeypatch.setattr(R, "_pink_door_box", lambda **k: None)
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda bgr, crop: [("F", 0.6, 0.6), ("随意门", 0.65, 0.57)])
    st, box = R._door_lock_state(bgr=np.zeros((10, 10, 3), dtype=np.uint8))
    assert (st, box) == ("open", None), (st, box)


def test_door_lock_state_no_prompt_no_door(monkeypatch):
    import numpy as np

    R = _R()
    monkeypatch.setattr(R, "_find_door_by_eyes", lambda **k: None)
    monkeypatch.setattr(R, "_pink_door_box", lambda **k: None)
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda bgr, crop: [("F", 0.6, 0.6), ("复活装置", 0.65, 0.57)])
    st, box = R._door_lock_state(bgr=np.zeros((10, 10, 3), dtype=np.uint8))
    assert (st, box) == (None, None), (st, box)


def test_flow_handles_open_without_box():
    s = _src()
    assert 'if _door_state == "open" and not _door_box:' in s, "flow 必须有「open 无框」分支"
    i = s.index('if _door_state == "open" and not _door_box:')
    seg = s[i:i + 1600]
    assert "_press_f_series(None, label_hint=_lab_o)" in seg, "open 无框：有提示就按 F"
    assert "本轮不动" in seg, "open 无框：没提示也不许落进小步搜索/走位"


def test_station_select_polls_until_gone():
    s = _src()
    i = s.index("def _handle_station_select")
    seg = s[i:i + 6000]
    assert "while True:" in seg and "_obs_invalidate()" in seg, "选站后要轮询（每轮先作废快照）"
    assert ">= 4.0" in seg, "轮询上限 4.0s（切区实测 2~5s）"
    assert "time.sleep(1.2)" not in seg[:5000] or "轮询" in seg[:5000], "旧的 sleep 1.2 + 单次读已换掉"
