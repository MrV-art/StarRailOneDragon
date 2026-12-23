# -*- coding: utf-8 -*-
"""看见敌人之后：不再逐轮重探，直接「小步 + 平A」连续打多次。

2026-12-17 run24 4/13 首领区死循环：旧实现每轮只平A 1 次、再 W 0.4s 就 return，
下一轮要「先探再走」重新看见名牌才动 ⇒ 两步前进把 boss 甩出视野 ⇒ 探针全空 ⇒
「本轮不走位」→ 8 步卡住 → 强制重置 → 重置后人在门边、boss 在背后 ⇒ 还是探不到。
作者定：**看见过名牌 = 确实有怪，就直接小步走 + 攻击反复多次**。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_seen_enemy_loops_attack_without_reprobing(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import move_policy as MP

    counts = {"click": 0, "probe": 0, "fast": 0, "slow": 0}

    monkeypatch.setattr(R, "_in_battle_now", lambda: False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "4/13|首领")
    monkeypatch.setattr(R, "_door_lock_state", lambda bgr=None, box=None: ("closed", None))
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("4", "13", "", "首领"))
    monkeypatch.setattr(R, "_stage_text", lambda: "(4/13)第一位面-首领")
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame")
    monkeypatch.setattr(R, "_load_engage_tried", lambda: {"4/13|首领"})
    monkeypatch.setattr(R, "_save_engage_tried", lambda *a, **k: None)
    monkeypatch.setattr(R, "_load_no_target_areas", lambda: set())
    monkeypatch.setattr(R, "_save_no_target_areas", lambda *a, **k: None)
    monkeypatch.setattr(R, "_see_enemy_fast",
                        lambda *a, **k: counts.__setitem__("fast", counts["fast"] + 1) or True)
    monkeypatch.setattr(R, "_see_enemy",
                        lambda *a, **k: counts.__setitem__("slow", counts["slow"] + 1) or True)
    monkeypatch.setattr(R, "_probe_enemy_by_z",
                        lambda *a, **k: counts.__setitem__("probe", counts["probe"] + 1) or False)
    monkeypatch.setattr(R, "_left_click",
                        lambda: counts.__setitem__("click", counts["click"] + 1))
    monkeypatch.setattr(R, "_park_cursor_mid", lambda: True)
    monkeypatch.setattr(R, "_check_attack_enabled", lambda: True)
    monkeypatch.setattr(R, "_log_battle_toggles", lambda *a, **k: None)
    monkeypatch.setattr(MP, "move_allowed", lambda *a, **k: True)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)
    R._DOOR_SEEN_OPEN.clear()
    from sr_od.app.div_uni.m7a_compat import auto as _auto

    monkeypatch.setattr(_auto, "press_key_down", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_auto, "press_key_up", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(_auto, "press_key", lambda *a, **k: None, raising=False)

    out = R._battle_step()
    assert counts["click"] == R._ATTACK_TRIES, (out, counts)
    assert R._ATTACK_TRIES >= 4, "要多打几次，不是 1 次就回去"
    assert counts["probe"] == 0, "看见敌人后循环内不许再按 Z 探针：%s" % (counts,)
    assert counts["fast"] <= 2, "看见过就不该每轮重探名牌：%s" % (counts,)
