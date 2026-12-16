# -*- coding: utf-8 -*-
"""运行时状态契约（2026-12-16 G6-3 整理；原 test_legacy_no_target_areas.py）.

旧路径 `div_uni_auto.run()` 已退役（G6-2），与它耦合的断言（盲走上限、旧 area key、
battle 分支源码扫描…）随旧路径删除；这里只保留**新路径仍在用**的契约：
  * 影子模式不许写持久化状态（防假走污染真实状态）
  * runtime_state.json 文件形状（写入契约：三键共存）
  * 状态文件里不许出现 '?'/'|' 这类毒键（读侧必须过滤）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _runner():
    from sr_od.app.div_uni.m7a_port import runner
    return runner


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


def test_state_file_has_no_poison_key():
    R = _runner()
    bad = [a for a in R._load_no_target_areas()
           if not a or a.startswith("?") or a.startswith("|") or a.lower() == "none"]
    assert bad == []
