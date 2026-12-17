# -*- coding: utf-8 -*-
"""入口链：模式选择页点完模式卡后到的是 du_home（有「继续进度」）⇒ 必须走状态机出边「继续进度」。

2026-12-17 run26 20:47 实机：在 `divergent_mode_select` 点「周期演算」卡（固定坐标 591,528）后，
界面变成 `divergent_main`（= du_home：乐园漫记页，有 继续进度 / 结束并结算），而入口分支只认
「启动「差分宇宙」/进入星阶模式/开始挑战」（challenge）⇒ 20:48:09「模式选择页没找到启动按钮」
⇒ 入口白重试 4 分钟（20:48→20:54）才由第 2 次入口从 du_home 点继续进度成功。
状态机表里 du_home 的出边本来就有（继续进度 → du_confirm），入口链没照它走。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_mode_select_card_then_continue_edge(monkeypatch):
    from sr_od.app.div_uni.m7a_compat import screen as S
    from sr_od.app.div_uni.m7a_port import entry as E
    from sr_od.app.div_uni.m7a_port import runner as R

    clicks = []
    seen = {"continue": True}
    monkeypatch.setattr(E, "clear_settlement_pages", lambda *a, **k: None)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "du_mode_select")
    monkeypatch.setattr(S, "is_in_run", lambda *a, **k: False)
    monkeypatch.setattr(S, "current_screen", lambda *a, **k: "divergent_mode_select")
    monkeypatch.setattr(E, "_seen", lambda key, timeout=0.0: bool(seen.get(key, False)))
    monkeypatch.setattr(E, "_click_std", lambda *a, **k: clicks.append(("std", a)))
    monkeypatch.setattr(E, "_click_text", lambda key, timeout=0.0, **k: clicks.append(("text", key)) or True)
    monkeypatch.setattr(S, "wait_for_screen_change", lambda *a, **k: True)

    assert E.navigate_to_mode_select(timeout=30.0, enter_run=True) is True
    keys = [c[1] for c in clicks]
    assert "challenge" not in keys, "到了 du_home 不该再去找 challenge：%r" % (clicks,)
    assert keys[-1] == "continue", "必须走 du_home 出边「继续进度」：%r" % (clicks,)
