# -*- coding: utf-8 -*-
"""2026-12-31 优化②③（作者定：只做受益大、风险低的）。

② `_battle_step(door_now=...)`：flow 本步开头已算门态（`_door_state_stable`）⇒ 复用，不再做第二遍门检测
   （实测 flow#19 01:17:07：门检测做两遍，第二次 ~4.4 s；3 个「开怪界面已变」步 ~32.5 s/步）。
③ unknown（切屏过渡帧，fail-closed）的一步后只 sleep 0.5 s（原来固定 2.0 s）就重看；
   其它无阶段行步骤不变。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

RUNNER = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def test_battle_step_reuses_door_state(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    monkeypatch.setattr(MP, "move_allowed", lambda *a, **k: True)
    monkeypatch.setattr(R, "_screen_kind", lambda *a, **k: "in_run")
    monkeypatch.setattr(R, "_in_battle_now", lambda *a, **k: False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "8/13|战斗")
    calls = []
    monkeypatch.setattr(R, "_door_lock_state", lambda *a, **k: calls.append(1) or ("open", None))
    out = R._battle_step(door_now="open")
    assert "门已睁眼" in out, out
    assert calls == [], "传了 door_now 就不要再调 _door_lock_state（第二遍门检测）"
    out2 = R._battle_step()
    assert "门已睁眼" in out2, out2
    assert calls == [1], "没传 door_now 时照旧现读门态"


def test_unknown_step_waits_less():
    src = RUNNER.read_text(encoding="utf-8")
    assert 'time.sleep(0.5 if "界面=unknown" in (_out_none or "") else 2.0)' in src
