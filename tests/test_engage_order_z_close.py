# -*- coding: utf-8 -*-
"""关 Z 面板前先松 W + 关完面板「攻击先手」（作者 2026-12-22 实机观察）。

现象：打开 Z 面板（敌方信息）并关掉以后，角色还往前冲了一段、走过怪（后面的攻击还能索敌到）。
原因：`_battle_step` 的走位循环一直按着 W；Z 弹出面板后调 `_close_enemy_info()`
      （z/esc 各睡 0.6s + 两次 OCR，约 2~4 s）期间 W 还按着 ⇒ 面板一关人继续向前冲。
      所以从画面上看是「关掉面板后先小步（冲）→ 再攻击」。
修：
  · `_battle_step` / `_battle_engage_by_z` 的 Z 分支：**先 `press_key_up("w")` 再 `_close_enemy_info()`**；
  · 之后的攻击循环本来就是攻击先手（左键 → 等 0.8s 读阶段行 → 小步 0.3s W），
    松掉 W 后关完面板的第一个动作就是「攻击」。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

RUNNER = _ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py"


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _func_src(name: str) -> str:
    src = RUNNER.read_text(encoding="utf-8")
    i = src.index("def %s(" % name)
    j = src.index("\ndef ", i + 10)
    return src[i:j]


def test_battle_step_releases_w_before_closing_z_and_attacks_first(monkeypatch):
    """关 Z 面板的顺序：松 W → 关面板 → 第一个动作是「攻击」（然后才是小步）。"""
    R = _runner()
    from sr_od.app.div_uni.m7a_compat import auto as _auto

    monkeypatch.setattr(R, "_in_battle_now", lambda: False, raising=False)
    monkeypatch.setattr(R, "_door_lock_state", lambda bgr=None: ("closed", None), raising=False)
    monkeypatch.setattr(R, "_see_enemy", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_see_enemy_fast", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_probe_enemy_by_z", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda *a, **k: "13/13|首领", raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "首领"), raising=False)
    monkeypatch.setattr(R, "_stage_text", lambda: "(13/13)第三位面-首领", raising=False)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_check_attack_enabled", lambda: True, raising=False)
    monkeypatch.setattr(R, "_load_engage_tried", lambda: set(), raising=False)
    monkeypatch.setattr(R, "_save_engage_tried", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_no_target_areas", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_log_battle_toggles", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_park_cursor_mid", lambda *a, **k: True, raising=False)
    R._ENGAGE_NO_TARGET_AREAS.clear()
    R._ENGAGE_TRIED_AREAS.clear()
    R._DOOR_SEEN_OPEN.clear()
    monkeypatch.setattr(R, "_FLOW_SEQ", 0, raising=False)

    seq: list[tuple] = []
    monkeypatch.setattr(_auto, "press_key_down", lambda k: seq.append(("down", k)), raising=False)
    monkeypatch.setattr(_auto, "press_key_up", lambda k: seq.append(("up", k)), raising=False)
    monkeypatch.setattr(_auto, "press_key", lambda k, *a, **kw: seq.append(("press", k)), raising=False)
    monkeypatch.setattr(R, "_enemy_info_open", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(R, "_close_enemy_info", lambda *a, **k: seq.append(("close_z",)) or True,
                        raising=False)
    monkeypatch.setattr(R, "_left_click", lambda *a, **k: seq.append(("click",)), raising=False)
    monkeypatch.setattr(R.time, "sleep", lambda *a, **k: None)

    out = R._battle_step()
    assert "确认有敌人" in out or "开怪成功" in out, out
    assert ("close_z",) in seq, f"应走到关 Z 面板分支：{seq}"
    i_close = seq.index(("close_z",))
    # ① 关面板之前必须先松 W（否则关完面板还会继续冲）
    assert ("up", "w") in seq[:i_close], f"关 Z 面板前没有先松 W：{seq[:i_close + 1]}"
    assert seq[i_close - 1] == ("up", "w"), f"紧挨着关面板前那一步应是松 W：{seq[i_close - 1:i_close + 1]}"
    # ② 关完面板后（跳过紧接着幂等的重复松 W）第一个**动作**是攻击（攻击 → 小步 → 攻击 → 小步 …）
    after = seq[i_close + 1:]
    k = 0
    while k < len(after) and after[k] == ("up", "w"):
        k += 1
    after = after[k:]
    assert after, f"关完面板后没有任何动作：{seq}"
    assert after[0] == ("click",), f"关完面板第一个动作必须是攻击，不是小步：{after[:3]}"
    assert after[1] == ("down", "w") and after[2] == ("up", "w"), (
        f"攻击之后才是小步（W 0.3s）：{after[:4]}")


def test_battle_engage_by_z_source_releases_w_before_close():
    """源码守卫（`_battle_engage_by_z` 同款 Z 分支）：`_close_enemy_info()` 之前必须有松 W。"""
    body = _func_src("_battle_engage_by_z")
    assert "_close_enemy_info()" in body
    pre = body[:body.index("_close_enemy_info()")]
    assert 'press_key_up("w")' in pre, "关 Z 面板前必须先松开 W（否则关完面板继续冲）"


def test_battle_step_source_releases_w_before_close():
    """源码守卫（`_battle_step`）：Z 分支 `_close_enemy_info()` 之前先松 W。"""
    body = _func_src("_battle_step")
    assert "_close_enemy_info()" in body
    pre = body[:body.index("_close_enemy_info()")]
    assert 'press_key_up("w")' in pre.split("if _enemy_info_open():")[-1], (
        "`_battle_step` 的 Z 分支里必须先松 W 再关面板")
