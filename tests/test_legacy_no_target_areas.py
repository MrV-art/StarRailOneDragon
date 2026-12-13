# -*- coding: utf-8 -*-
"""B 步骤 1+2 的回归：旧路径复用新路径的「本区无敌人」记忆。

作者 2026-12-13：「因为怪已经死了，你当然撞不到怪」——
旧路径只按区域类型白名单排除，没有"本区无敌人"记忆 ⇒ 首领区（怪已清完、门还闭眼）
盲走满预算 80 秒并重跑 3 圈。新路径 2026-12-01 已有，这里检查旧路径**复用同一份**。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)

SRC_DU = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"


def _du():
    import div_uni_auto

    return div_uni_auto


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_blind_walk_cap_is_short():
    """盲走上限必须远小于旧预算（80s），否则又变成空转。"""
    assert _du().LEGACY_BLIND_WALK_SECONDS <= 20.0


def test_load_delegates_to_runner(monkeypatch):
    """读「无敌人」集合必须走 runner 的唯一实现（单一来源）。"""
    R = _runner()
    monkeypatch.setattr(R, "_load_no_target_areas", lambda: {"7/13|战斗"}, raising=False)
    assert _du()._load_no_target_areas() == {"7/13|战斗"}


def test_save_delegates_to_runner(monkeypatch):
    R = _runner()
    got = {}
    monkeypatch.setattr(R, "_save_no_target_areas", lambda a: got.update(x=list(a)), raising=False)
    _du()._save_no_target_areas({"9/13|首领"})
    assert got.get("x") == ["9/13|首领"]


def test_area_key_format_matches_runner(monkeypatch):
    """旧路径的区域键格式必须与 runner 一致（`9/13|首领`），否则两份记忆互不相认。

    ★ 2026-12-13：改成**打桩**，不再依赖实时区域 —— 游戏停在菜单里时
      `_area_key()` 读不到进度号，键会（正确地）返回空串，旧断言会误红。
    """
    DU = _du()
    R = _runner()
    monkeypatch.setattr(DU, "_area_key", lambda: ("首领", "9/13"), raising=False)
    key = DU._no_target_key()
    assert "|" in key, f"键 {key!r} 没有分隔符"
    prog, _, kind = key.partition("|")
    assert "/" in prog, f"进度号应形如 9/13，实际 {prog!r}"
    assert kind == "首领"
    # runner 侧同格式
    assert hasattr(R, "_current_area_key")


def test_battle_branch_has_no_target_guard():
    """源码：战斗区分支必须**先**查无敌人再开怪。"""
    text = SRC_DU.read_text(encoding="utf-8")
    i_guard = text.find("已判定**无敌人**")
    i_tech = text.find("if _tech_on:")
    assert i_guard > 0, "缺少「本区已判定无敌人」分支"
    assert i_guard < i_tech, "无敌人判据必须在开怪/秘技之前"


def test_battle_branch_has_door_open_guard():
    """源码：门已睁眼 ⇒ 让位走门（别去清已清完的区域）。

    ★ 判据必须是旧路径自己的 `door_eyes_open()`（返回 (open, 眼睛数)），
      且要求 **≥2 只眼** —— 作者 2026-11-09 实测「闭眼门被判 open=True」（视觉判据不可靠）。
    """
    text = SRC_DU.read_text(encoding="utf-8")
    assert "door_eyes_open(_d_now)" in text, "没走旧路径的睁眼判据"
    assert '_open_now and int(_eyes_now or 0) >= 2' in text, "睁眼判据没有要求 ≥2 只眼"
    assert "先走门" in text


def test_blind_walk_uses_cap():
    """源码：循环预算必须用 min(budget, LEGACY_BLIND_WALK_SECONDS)。"""
    text = SRC_DU.read_text(encoding="utf-8")
    assert "_walk_budget = min(budget, LEGACY_BLIND_WALK_SECONDS)" in text
    assert "while time.time() - t0 < _walk_budget:" in text


def test_shadow_blocks_persistent_state(tmp_path, monkeypatch):
    """影子模式**不许**写持久化状态（否则假走会污染后续真实运行）。"""
    from sr_od.app.div_uni.m7a_port import shadow

    assert "_save_no_target_areas" in shadow._RUNNER_FUNCS
    R = _runner()
    fake = tmp_path / "runtime_state.json"
    monkeypatch.setattr(R, "_runtime_state_path", lambda: fake, raising=False)
    with shadow.shadow_input() as sh:
        R._save_no_target_areas({"1/13|战斗"})
    assert not fake.is_file(), "影子模式仍然写了状态文件"
    assert any("_save_no_target_areas" in x for x in sh.intents)


def test_runtime_state_file_shape(tmp_path, monkeypatch):
    """状态文件的**写入契约**（2026-12-13：改成纯契约测试，不依赖磁盘现状）。

    原来读真实 runtime_state.json，但它是多用途的、还会被别的测试/实机改，
    全套跑时偶发假红（单独跑却通过）。现在只验证 writer 的产出形状。
    """
    R = _runner()
    p = tmp_path / "runtime_state.json"
    monkeypatch.setattr(R, "_runtime_state_path", lambda: p, raising=False)

    R._save_no_target_areas({"9/13|首领", "1/13|战斗"})
    R._save_probe_budget({"9/13|首领": 2})
    R._save_overshoot({"9/13|首领": {"prev_err": -74.0, "scale": 1.0}})

    data = json.loads(p.read_text(encoding="utf-8"))
    # 三个键必须共存（先写的不许被后来的覆盖掉）
    assert set(data) >= {"engage_no_target_areas", "search_counts", "center_overshoot"}
    assert isinstance(data["engage_no_target_areas"], list)
    for item in data["engage_no_target_areas"]:
        assert isinstance(item, str) and "|" in item
    assert all(isinstance(v, int) for v in data["search_counts"].values())
    for v in data["center_overshoot"].values():
        assert isinstance(v, dict) and "scale" in v


def test_key_empty_when_progress_unreadable(monkeypatch):
    """★ 2026-12-13 事故：读不到进度号时兜底成 '?' ⇒ 毒键 '?|' 存进状态文件，
    任何读不到进度号的地方都命中它，把**有怪的区域**也当成「无敌人」。
    修复后：读不到 ⇒ 空串 ⇒ 守卫里 `if _nk and ...` 自然不生效。
    """
    DU = _du()
    for kind, prog in (("", ""), ("首领", "?"), ("首领", ""), ("首领", "0")):
        monkeypatch.setattr(DU, "_area_key", lambda k=kind, pr=prog: (k, pr), raising=False)
        assert DU._no_target_key() == "", f"{kind!r},{prog!r} 应返回空串"


def test_key_normal_unchanged(monkeypatch):
    """正常读到进度号时格式不变（与 runner 同格式）。"""
    DU = _du()
    monkeypatch.setattr(DU, "_area_key", lambda: ("首领", "9/13"), raising=False)
    assert DU._no_target_key() == "9/13|首领"


def test_state_file_has_no_poison_key():
    """状态文件里不许出现 '?|' 这类毒键。"""
    DU = _du()
    bad = [a for a in DU._load_no_target_areas() if not a or a.startswith("?") or a.startswith("|")]
    assert bad == [], f"状态文件里有毒键：{bad}"
