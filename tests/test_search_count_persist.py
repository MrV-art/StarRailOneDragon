# -*- coding: utf-8 -*-
"""护栏：小步搜索计数必须**落盘**（单步跨进程有效）。

2026-12-13 单步实录：step2/step3 都报「小步搜索第 1/4 步」——
因为 `_SEARCH_COUNT` 是内存字典，而单步每步是新进程 ⇒ 计数永远归零 ⇒
搜索走不完、也永远不报 `BLOCKED_NO_DOOR_AFTER_SEARCH`。

作者裁决 A：计数落盘，与「无敌人记忆」共用 `debug/runtime_state.json`。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_helpers_exist():
    R = _R()
    assert hasattr(R, "_load_probe_budget") and hasattr(R, "_save_probe_budget")


def test_roundtrip(monkeypatch, tmp_path):
    """写入后能读回；文件里字段名是 search_counts。"""
    R = _R()
    monkeypatch.setattr(R, "_runtime_state_path", lambda: tmp_path / "runtime_state.json")
    R._save_probe_budget({"9/13|首领": 3})
    assert R._load_probe_budget() == {"9/13|首领": 3}
    data = json.loads((tmp_path / "runtime_state.json").read_text(encoding="utf-8"))
    assert data["search_counts"] == {"9/13|首领": 3}


def test_missing_file_returns_empty(monkeypatch, tmp_path):
    R = _R()
    monkeypatch.setattr(R, "_runtime_state_path", lambda: tmp_path / "nope.json")
    assert R._load_probe_budget() == {}


def test_source_uses_persisted_counter():
    """源码：使用点不许再直接读写内存字典 `_SEARCH_COUNT`。"""
    text = SRC.read_text(encoding="utf-8")
    body = text.split("_SEARCH_DX = 0.012", 1)[1][:800]
    assert "_load_probe_budget()" in body, "使用点没有读落盘计数"
    assert "_save_probe_budget(" in body, "使用点没有写落盘计数"
    assert "_SEARCH_COUNT[_search_key] = _n + 1" not in body, "还在写内存字典"


def test_counter_caps_at_four_and_then_blocks():
    """计数到 4 之后必须走 BLOCKED 报错（源码结构）。"""
    text = SRC.read_text(encoding="utf-8")
    assert "BLOCKED_NO_DOOR_AFTER_SEARCH" in text
    assert "if _n < 4:" in text
