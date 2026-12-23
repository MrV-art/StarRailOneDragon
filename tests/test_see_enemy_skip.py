# -*- coding: utf-8 -*-
"""优化 #1-D（2026-12-23）：刚见过睁眼门（本区已清完）的走门步里，refresh 跳过 `_see_enemy()`。

背景（profile_run65）：`_see_enemy` 30 次 / 38.7 s（8 分钟里 8%），平均 1.29 s/次
（`_see_enemy_ocr` 两级 ROI OCR 1.08 s/次，没怪时必走满）；14 个走门步前各一次 = 18.3 s 纯白判。
既有规则「**门已睁眼 ⇒ 本区已清完**」（`_battle_step` 同款）⇒ 这些步里没有怪，obs.enemy 必为 False。
改：`refresh()` 的 enemy 项先过 `_should_check_enemy(stage_text)`：刚见过睁眼门（同区、≤2 步）→ 不查
（`cache["enemy"]=False`）；其余步骤照旧 `_see_enemy()`。other 判据（f/icon/door_box）不变。
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_should_check_enemy_skips_when_door_seen(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list = []
    monkeypatch.setattr(R, "_door_seen_recently", lambda t=None: calls.append(t) or True, raising=False)
    assert R._should_check_enemy("（5/13）第二位面-战斗") is False
    assert calls == ["（5/13）第二位面-战斗"], "应把本步 stage_text 传给 _door_seen_recently（不额外 OCR）"


def test_should_check_enemy_default_true(monkeypatch):
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_door_seen_recently", lambda t=None: False, raising=False)
    assert R._should_check_enemy("x") is True

    def boom(_t=None):
        raise RuntimeError("simulated")

    monkeypatch.setattr(R, "_door_seen_recently", boom, raising=False)
    assert R._should_check_enemy("x") is True, "闸门出错要 fail-open（照旧查敌人）"


def test_refresh_gates_enemy_and_passes_stage_text():
    """源码守卫：refresh 的 enemy 项在 `_should_check_enemy(stage_text)` 后面；两处调用传 text。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    src = inspect.getsource(R._our_loop)
    assert "def refresh(panel_name, stage_text=None):" in src
    assert "refresh(panel_name, text)" in src
    assert "refresh(None, text)" in src
    i = src.index("    def refresh(")
    j = src.index("    def world_of(", i)
    block = src[i:j]
    assert "_should_check_enemy(stage_text)" in block
    assert block.index("_should_check_enemy(stage_text)") < block.index("cache[key_name] = bool(fn())"), \
        "enemy 闸门必须在取判据之前（不能先调 _see_enemy 再判）"
    assert 'cache["enemy"] = False' in block


def test_flow_skips_in_battle_now_when_door_seen():
    """优化 #1-E：flow 的战斗判定必须过 `not _door_seen_recently(stage_text)` 闸门（同一条规则：
    门已睁眼 ⇒ 本区已清完 ⇒ 无怪 ⇒ 不可能在战斗）。其余步骤照旧 `_in_battle_now()`。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    src = inspect.getsource(R._flow_step_once_raw)
    assert "if not _door_seen_recently(stage_text) and _in_battle_now():" in src
    # flow 里 `_in_battle_now()` 只允许这一处（不许绕过闸门再调）
    code_lines = [ln for ln in src.splitlines()
                  if "_in_battle_now()" in ln and not ln.lstrip().startswith("#")]
    assert len(code_lines) == 1, code_lines
