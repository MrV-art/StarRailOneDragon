# -*- coding: utf-8 -*-
"""C3：旧路径收进 `--legacy` / `run(legacy=True)`（作者 2026-12-14）。

语义：
    * 新路径 = 默认（`USE_NEW_AREA_STEP=1` + `USE_NEW_BATTLE_STEP=1`）；
    * **一键回旧** = `div_uni_auto.set_legacy_mode(True)` 或 `run(legacy=True)`
      或命令行 `tools/dbg/run_continuous.py --legacy`；
    * 回旧时**不许**顺手关掉安全护栏（状态机守卫、结算护栏都保持开启）。

这是"换实现要留开关 + 旧路径可回退"的落地测试。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"
CONT = _ROOT / "tools" / "dbg" / "run_continuous.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_set_legacy_mode_flips_both_switches():
    os.environ.pop("USE_NEW_AREA_STEP", None)
    os.environ.pop("USE_NEW_BATTLE_STEP", None)
    from sr_od.app.div_uni import div_uni_auto as DU

    try:
        DU.set_legacy_mode(True)
        assert DU.USE_NEW_AREA_STEP is False
        assert DU.USE_NEW_BATTLE_STEP is False
        DU.set_legacy_mode(False)
        assert DU.USE_NEW_AREA_STEP is True
        assert DU.USE_NEW_BATTLE_STEP is True
    finally:
        DU.set_legacy_mode(False)


def test_legacy_keeps_safety_guards_on():
    """回旧路径**不许**顺手关护栏：状态机守卫必须仍为开。"""
    from sr_od.app.div_uni import div_uni_auto as DU

    try:
        DU.set_legacy_mode(True)
        assert DU.USE_STATE_MACHINE_GUARD is True, "旧路径也必须保留状态机守卫"
    finally:
        DU.set_legacy_mode(False)


def test_run_accepts_legacy_kwarg():
    src = SRC.read_text(encoding="utf-8")
    # 注意：文件里还有别的 `def run(self)`，必须定位模块级的 `def run(max_areas`
    i = src.index("def run(max_areas")
    head = src[i:i + 240]
    assert "legacy=False" in head
    assert "set_legacy_mode(True)" in src[i:i + 400]


def test_cli_has_legacy_flag():
    src = CONT.read_text(encoding="utf-8")
    assert '"--legacy"' in src
    assert "DU.set_legacy_mode(True)" in src


def test_default_is_new_path():
    """默认必须是新路径（C1/C2 的既有裁决），不能因为加 legacy 而改默认。"""
    src = SRC.read_text(encoding="utf-8")
    assert 'USE_NEW_AREA_STEP", "1"' in src
    assert 'USE_NEW_BATTLE_STEP", "1"' in src
