# -*- coding: utf-8 -*-
"""9/13 首领卡点（2026-12-15）三个修复的离线回归。

1. 清场标记 key 的 None/空防护（旧代码把 None 存成字面量 "None" ⇒ 之后读空阶段行就误判已清场）
2. `_first_entry` 口径对齐：也要查 disk 的 engage_tried（新进程内存空集 ⇒ 同一区又被当首次进区）
3. 看见敌人 ⇒ 撤销「本区无敌人」（no_target）标记
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


# ---------------- 1. 清场 key 防护 ----------------

def test_cleared_key_of_none_and_empty():
    R = _R()
    assert R._cleared_key_of(None) == ""
    assert R._cleared_key_of("") == ""
    assert R._cleared_key_of("None") == ""
    assert R._cleared_key_of("  ") == ""
    assert R._cleared_key_of(("9", "13", "一", "首领")) == "9/13|首领"
    assert R._cleared_key_of("9/13|首领") == "9/13|首领"


def test_is_area_cleared_empty_never_true(tmp_path, monkeypatch):
    R = _R()
    cleared = tmp_path / "cleared_area.txt"
    monkeypatch.setattr(R, "_cleared_path", lambda: cleared, raising=False)
    monkeypatch.setattr(R, "_CLEARED_AREA", "", raising=False)
    # 磁盘里是旧 bug 留下的字面量 "None"
    cleared.write_text("None", encoding="utf-8")
    assert R._is_area_cleared("") is False
    assert R._is_area_cleared(None) is False
    assert R._is_area_cleared("9/13|首领") is False


def test_mark_area_cleared_refuses_empty(tmp_path, monkeypatch):
    R = _R()
    cleared = tmp_path / "cleared_area.txt"
    monkeypatch.setattr(R, "_cleared_path", lambda: cleared, raising=False)
    monkeypatch.setattr(R, "_CLEARED_AREA", "", raising=False)
    R._mark_area_cleared(None)
    R._mark_area_cleared("")
    assert not cleared.exists(), "空 key 不许落盘"
    R._mark_area_cleared(("9", "13", "二", "首领"))
    assert cleared.read_text(encoding="utf-8") == "9/13|首领"
    assert R._is_area_cleared("9/13|首领") is True


# ---------------- 2. _first_entry 也看盘 ----------------

def _battle_env(monkeypatch, *, tried_disk=(), see=False, probe=False):
    R = _R()
    monkeypatch.setattr(R, "_in_battle_now", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(R, "_current_area_key", lambda: "13/13|首领", raising=False)
    monkeypatch.setattr(R, "_door_lock_state", lambda bgr=None, box=None: ("closed", None), raising=False)
    monkeypatch.setattr(R, "_stage_key", lambda *a, **k: ("13", "13", "", "首领"), raising=False)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    monkeypatch.setattr(R, "_see_enemy_fast", lambda *a, **k: see, raising=False)
    monkeypatch.setattr(R, "_see_enemy", lambda *a, **k: see, raising=False)
    monkeypatch.setattr(R, "_probe_enemy_by_z", lambda *a, **k: probe, raising=False)
    monkeypatch.setattr(R, "_load_engage_tried", lambda: set(tried_disk), raising=False)
    monkeypatch.setattr(R, "_save_engage_tried", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_save_no_target_areas", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(R, "_load_no_target_areas", lambda: set(), raising=False)
    try:
        from sr_od.app.div_uni.m7a_port import move_policy as MP
        monkeypatch.setattr(MP, "move_allowed", lambda *a, **k: True, raising=False)
    except Exception:
        pass
    R._ENGAGE_TRIED_AREAS.clear()
    R._ENGAGE_NO_TARGET_AREAS.clear()
    return R


def test_first_entry_false_when_disk_says_tried(monkeypatch):
    """内存集合是空的（新进程），但 disk 说本区已尝试开怪 ⇒ 不许当「首次进区」盲走。"""
    R = _battle_env(monkeypatch, tried_disk={"13/13|首领"}, see=False, probe=False)
    out = R._battle_step()
    assert "首次进本区" not in out, out
    assert "一轮探针" in out, out
    assert "13/13|首领" not in R._ENGAGE_NO_TARGET_AREAS


def test_first_entry_true_when_never_tried(monkeypatch):
    """内存、disk 都没有 ⇒ 真是首次 ⇒ 走「首次盲走」分支（原有行为不变）。"""
    R = _battle_env(monkeypatch, tried_disk=(), see=False, probe=False)
    out = R._battle_step()
    assert "首次进本区" in out or "无敌人" in out, out


# ---------------- 3. 看见敌人 ⇒ 撤销 no_target ----------------

def test_revoke_no_target_removes_and_saves(monkeypatch):
    R = _R()
    saved = {}
    monkeypatch.setattr(R, "_save_no_target_areas", lambda a: saved.update(x=set(a)), raising=False)
    R._ENGAGE_NO_TARGET_AREAS.clear()
    R._ENGAGE_NO_TARGET_AREAS.add("13/13|首领")
    R._revoke_no_target("13/13|首领")
    assert "13/13|首领" not in R._ENGAGE_NO_TARGET_AREAS
    assert saved.get("x") == set()
    R._revoke_no_target("")          # 空 key 不抛


def test_battle_step_clears_no_target_when_enemy_seen(monkeypatch):
    """本区被记过 no_target，但这一轮看见敌人 ⇒ 标记作废。"""
    R = _battle_env(monkeypatch, tried_disk={"13/13|首领"}, see=True, probe=True)
    R._ENGAGE_NO_TARGET_AREAS.add("13/13|首领")
    monkeypatch.setattr(R, "_check_attack_enabled", lambda: False, raising=False)
    R._battle_step()
    assert "13/13|首领" not in R._ENGAGE_NO_TARGET_AREAS


def test_gate_source_has_revoke():
    """源码层：_battle_step / flow 战斗分支里都必须有撤销调用。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    assert src.count("_revoke_no_target(") >= 3
    assert "(data.get(\"engage_no_target_areas\") or [])" in src
