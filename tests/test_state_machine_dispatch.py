# -*- coding: utf-8 -*-
"""状态机：**判据归属 + 出边**（2026-12-17 run25 19:51 实机，作者：「确认是状态机问题就改状态机」）。

事故：重置后落到「差分宇宙·模式选择」页（标题「模式选择」+ 常规演算/周期演算 + 结束并结算/继续进度），
  · `_screen_kind` 把它判成 `du_home`（`du_home` 的判据是「有继续进度/结束并结算」且排在前面）；
  · `_flow_step_once_raw` 的 `du_home` 分支只做领奖，其余掉到「单步暂不处理」；`du_mode_select` 根本没分支。
  ⇒ 主循环原地空转 10 分钟（docs/状态机.md 的状态表里这两行**早就写了出边**，dispatcher 没实现）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

#: 真机帧 `debug/frames/20261217/0435_195114.jpg` 实测 OCR（模式选择页）
MODE_SELECT_ROWS = [
    ("差分宇宙", 0.07, 0.05), ("模式选择", 0.08, 0.07),
    ("常规演算", 0.31, 0.23), ("当前星阶", 0.33, 0.28), ("X9", 0.25, 0.31), ("智械帝皇", 0.33, 0.31),
    ("进行中", 0.04, 0.38), ("周期演算", 0.31, 0.42), ("周期演算已完成", 0.31, 0.54),
    ("拟合等级已到上限", 0.31, 0.58), ("探索进度：4/13", 0.11, 0.63),
    ("结束并结算", 0.14, 0.70), ("继续进度", 0.31, 0.70), ("UID:100004014", 0.05, 0.97),
]


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_mode_select_page_is_not_du_home(monkeypatch):
    """★ 判据归属：模式选择页也有「继续进度/结束并结算」⇒ 必须先判 du_mode_select。

    ★ 2026-12-17（21:52 全套跑时假失败）：原来传 bgr=None ⇒ `_screen_kind` 会读**实时屏**
    （`_ocr_line(暂停裁剪)` / `_f_prompt()` / `_frame_grab()`）⇒ 游戏恰好在 大世界入口 时判成
    world_entrance。改成**传一帧假图**（只认帧、不问实时屏）⇒ 与游戏状态无关。
    """
    import numpy as np

    R = _R()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(MODE_SELECT_ROWS), raising=False)
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    assert R._screen_kind(bgr=frame) == "du_mode_select"


def test_flow_dispatcher_has_exit_for_every_doc_state():
    """★ 出边：docs/状态机.md 状态表里的每个状态，`_flow_step_once_raw` 里都要有分支（不许静默掉兜底）。"""
    doc = (ROOT / "docs" / "状态机.md").read_text(encoding="utf-8")
    states = sorted(set(re.findall(r"^\|\s*`([a-z_]+)`\s*\|", doc, re.M)))
    assert states, "没解析到状态表"
    src = (SRC / "runner.py").read_text(encoding="utf-8")
    i = src.index("def _flow_step_once_raw(")
    j = src.find("\ndef ", i + 10)
    body = src[i:j if j > 0 else len(src)]
    missing = [st for st in states if f'"{st}"' not in body]
    assert not missing, f"状态机表里这些状态在 flow dispatcher 里没有分支：{missing}"


class _WS:
    @staticmethod
    def log_once(rows=None):
        return "本周积分=0/18000（未满）"

    @staticmethod
    def is_weekly_capped(rows=None):
        return False


def _env(monkeypatch, kind):
    R = _R()
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: kind, raising=False)
    monkeypatch.setattr(R, "_find_event_titles", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(R, "_decide", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_ws_claim_tried", [False], raising=False)
    monkeypatch.setattr("sr_od.app.div_uni.m7a_port.weekly_score", _WS, raising=False)
    clicks = []

    def _click(text, crop, *a, **k):
        clicks.append((text, tuple(crop)))
        return text == "继续进度"

    monkeypatch.setattr(R, "_click_reset_button", _click, raising=False)
    return R, clicks


def test_flow_du_mode_select_clicks_continue(monkeypatch):
    """du_mode_select 的出边（状态表）：点「继续进度」（crop = RESET_CROP_RESUME）。"""
    R, clicks = _env(monkeypatch, "du_mode_select")
    out = R._flow_step_once_raw()
    assert "继续进度" in out, out
    assert clicks == [("继续进度", tuple(R.RESET_CROP_RESUME))], clicks


def test_flow_du_home_clicks_continue_or_start(monkeypatch):
    """du_home 的出边（状态表）：先「继续进度」再「开始游戏」（crop = RESET_CROP_START）。"""
    R, clicks = _env(monkeypatch, "du_home")
    out = R._flow_step_once_raw()
    assert "继续进度" in out, out
    assert clicks == [("继续进度", tuple(R.RESET_CROP_START))], clicks
