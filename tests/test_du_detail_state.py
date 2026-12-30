# -*- coding: utf-8 -*-
"""2026-12-30（作者：已知界面补进状态机）：差分宇宙「周期演算 / 常规演算」详情页（du_detail）。

由来：19:08 实机把游戏留在详情页（右下「启动「差分宇宙」」）⇒ `_screen_kind()`=unknown
⇒ ensure_ready「界面持续 unknown（15s）⇒ fail-closed」⇒ 整轮没跑起来（返回 3）。
现在：_screen_kind 认它是 `du_detail`；ui_flow.classify / EXIT / MAIN_NEXT_ALLOW 有它的行；
entry 从这页直接点「启动 / 进入星阶模式」；flow 单步与重置链都能点它进局。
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


#: 实机 16:52 帧（windows-computer-use-1c5441...png）OCR 行（归一化坐标，近似）
DETAIL_ROWS = [
    ("差分宇宙：乐园漫记", 0.60, 0.12), ("难度 V", 0.93, 0.12),
    ("通过可获得积分", 0.62, 0.18), ("18000", 0.94, 0.18),
    ("周期演算：世间另我", 0.62, 0.27), ("本周首领敌人", 0.60, 0.56),
    ("启动「差分宇宙」", 0.83, 0.83),
]


def test_classify_du_detail():
    UF = _UF()
    assert UF.classify("启动「差分宇宙」|通过可获得积分|本周首领敌人|周期演算：世间另我") == "du_detail"
    assert UF.classify("进入星阶模式|通过可获得积分") == "du_detail"
    # 模式选择页（常规演算 + 周期演算，无按钮）仍判 du_mode_select
    assert UF.classify("模式选择|常规演算|周期演算") == "du_mode_select"


def test_screen_kind_detects_du_detail_via_rows(monkeypatch):
    R = _R()
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(DETAIL_ROWS))
    monkeypatch.setattr(R, "_ocr_line", lambda *a, **k: "", raising=False)
    assert R._screen_kind(None) == "du_detail"


def test_ui_flow_exit_edge_points_to_in_run():
    UF = _UF()
    rows = [r for r in UF.EXIT if r[0] == "du_detail"]
    assert rows, "EXIT 表缺 du_detail 行（状态机完备性/界面出口闸门要它）"
    assert rows[0][3] == "in_run"
    assert "du_detail" in UF.MAIN_NEXT_ALLOW


def test_entry_starts_from_detail_page(monkeypatch):
    from sr_od.app.div_uni.m7a_port import entry as E
    from sr_od.app.div_uni.m7a_port import ui_flow as UF
    from sr_od.app.div_uni.m7a_compat import screen as S

    acts = []
    monkeypatch.setattr(E, "clear_settlement_pages", lambda: None)
    monkeypatch.setattr(E, "_seen", lambda key, timeout=0: key == "challenge")
    # ★ 2026-12-30：entry 改走 ui_flow._act（闸门㉖ 不许在 entry 新增裸 OCR 点击）⇒ 记录 _act 的动作
    monkeypatch.setattr(UF, "_act", lambda action: acts.append(action) or True)
    monkeypatch.setattr(S, "wait_for_screen_change", lambda *a, **k: True)
    monkeypatch.setattr(S, "is_in_run", lambda: True)
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "du_detail")
    assert E.navigate_to_mode_select(timeout=30) is True
    assert acts == [("text", "challenge")], acts
