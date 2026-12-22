# -*- coding: utf-8 -*-
"""2026-12-22（run52 实机 ×2）：选择页的「拥有祝福 / 拥有方程」详情浮层（点「查看祝福与方程」展开）。

run52：战斗中「二倍速=off」误点 (0.865,0.06)（在选择页上 =「查看祝福与方程」）→ 展开浮层、标题被盖住
→ `_screen_kind` unknown → fail-closed 165 s → 强制重置。修：给浮层一个状态 choice_detail + 点「收起」。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


def _UF():
    from sr_od.app.div_uni.m7a_port import ui_flow
    return ui_flow


def test_classify_overlay_and_normal():
    UF = _UF()
    assert UF.classify("拥有祝福|查看方程详情|收起|拥有方程") == "choice_detail"
    assert UF.classify("拥有祝福|收起") == "choice_detail"
    # 正常选择页（有标题、有「查看祝福与方程」）不能被误判
    assert UF.classify("查看祝福与方程|选择祝福|简略描述|确认") == "choice"


def test_screen_kind_detects_overlay_via_rows(monkeypatch):
    R = _R()
    rows = [("拥有祝福", 0.04, 0.04), ("查看方程详情", 0.93, 0.04), ("拥有方程", 0.04, 0.16),
            ("收起", 0.95, 0.29), ("确认", 0.88, 0.88)]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: rows)
    # ★ 2026-12-22：实机隔离 —— bgr=None 时 `_screen_kind` 会走 `_ocr_line(RESET_CROP_STAGE)`
    #   读**实时屏**（游戏正好停在局内战斗区 ⇒ 判 in_run、测试假失败）。注入行就是"没有阶段行"。
    monkeypatch.setattr(R, "_ocr_line", lambda *a, **k: "", raising=False)
    assert R._screen_kind(None) == "choice_detail"
    # 正常选择页保留 choice_page
    rows2 = [("差分宇宙", 0.07, 0.04), ("选择祝福", 0.08, 0.07), ("查看祝福与方程", 0.84, 0.06),
             ("确认", 0.88, 0.88)]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: rows2)
    assert R._screen_kind(None) == "choice_page"


def test_close_choice_detail_clicks_collapse(monkeypatch):
    R = _R()
    clicks = []
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda im, box: [("收起", 0.95, 0.29)])
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)) or True)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "choice_page")
    assert R._close_choice_detail() is True
    assert clicks == [(0.95, 0.29)], clicks


def test_close_choice_detail_fallback_point(monkeypatch):
    R = _R()
    clicks = []
    monkeypatch.setattr(R, "_ocr_crop_rows", lambda im, box: [])
    monkeypatch.setattr(R, "_send_click_norm", lambda x, y: clicks.append((x, y)) or True)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "choice_detail")
    assert R._close_choice_detail() is False
    assert clicks == [(0.95, 0.29)], clicks


def test_ui_flow_has_out_edge_and_oracle_allow():
    UF = _UF()
    assert any(row[0] == "choice_detail" for row in UF.EXIT), "ui_escape 闸门：choice_detail 必须有出边"
    assert "choice_detail" in UF.MAIN_NEXT_ALLOW
    assert "choice_page" in UF.MAIN_NEXT_ALLOW["choice_detail"]
    # 状态机认它在局内（screen.is_in_run 别名表）
    assert UF.is_in_area_state("choice_detail") is True


def test_flow_has_choice_detail_branch():
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    assert 'if kind == "choice_detail":' in src
    assert "_close_choice_detail()" in src
