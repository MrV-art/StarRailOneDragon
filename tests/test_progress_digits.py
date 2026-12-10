# -*- coding: utf-8 -*-
"""进度判定只用数字（作者 2026-12-10 裁决）。

实测背景：区域名 OCR 不稳 —— 同一屏读成 `战斗` / `战斗-` / `战` / `战汇`，
两次造成「假过区」（进度 6/13 没变却报阶段推进）。而 `6/13` 这两个数字很稳。
⇒ 进度 = (当前, 总数)；区域名只用于"这区要不要先开怪"，读不出时沿用上一次。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _key(text: str):
    R = _R()
    return R._parse_stage(R._norm_stage_text(text))


def _pk(text: str):
    return _R()._progress_key(_key(text))


def test_progress_key_is_digits_only():
    """进度键必须是 (当前, 总数) 两个数字 —— 不含中文区域名。"""
    k = _pk("(6/13)第二位面-战斗")
    assert k == ("6", "13"), k


def test_station_ocr_variants_have_same_progress():
    """区域名的各种读法必须给出**同一个**进度（否则又是假过区）。"""
    base = _pk("(6/13)第二位面-战斗")
    for t in ("(6/13)第二位面-战斗-", "(6/13)第二位面-战", "(6/13)第二位面-战汇",
              "(6/13)第二位面-???"):
        assert _pk(t) == base, f"{t} 的进度 {_pk(t)} 与 {base} 不同"


def test_garbled_station_keeps_numbers_usable():
    """区域名读不出时，数字仍必须可用（station 置空而不是整行丢弃）。"""
    k = _key("(6/13)第二位面-战汇")
    assert k is not None, "数字有效就不许丢整行"
    assert k[0] == "6" and k[1] == "13"
    assert k[3] == ""


def test_real_progress_still_differs():
    assert _pk("(7/13)第二位面-战斗") != _pk("(6/13)第二位面-战斗")


def test_plane_flicker_is_not_progress():
    """位面「一/二」抖动不算过区（历史 r83 的问题，仍然要挡住）。"""
    assert _pk("(9/13)第一位面-首领") == _pk("(9/13)第二位面-首领")


def test_invalid_numbers_rejected():
    """数字不合法（当前>总数、总数过大）⇒ 整行无效。"""
    assert _key("(25/13)第一位面-战斗") is None
    assert _key("(6/99)第一位面-战斗") is None


def test_unreadable_stage_is_not_progress():
    """本帧读不出阶段行（k2=None）⇒ 不许当成推进。

    复刻 `_advance_stage_loop` 的判定表达式：
        _pk0 = _progress_key(k0) if k0 else None
        _pk2 = _progress_key(k2) if k2 else None
        changed = _pk0 is not None and _pk2 is not None and _pk2 != _pk0
    （`_progress_key(None)` 的语义是"回读实时屏"，所以判空必须由调用方先做——这里正测这一点。）
    """
    R = _R()
    k0 = _key("(6/13)第二位面-战斗")
    for k2 in (None, ""):
        _pk0 = R._progress_key(k0) if k0 else None
        _pk2 = R._progress_key(k2) if k2 else None
        assert _pk0 is not None
        assert _pk2 is None
        assert not (_pk0 is not None and _pk2 is not None and _pk2 != _pk0), (
            f"k2={k2!r} 被判成推进（假成功）")

    assert _key("(6/13)第二位面") is None, "无区域名的过渡帧按无效读处理"


def test_area_type_memory_keeps_battle():
    """区域名读不出时，`_area_needs_engage_first` 应沿用上一次已知类型。"""
    R = _R()
    R._LAST_AREA_TYPE["type"] = ""
    R._LAST_AREA_TYPE["key"] = None
    R._remember_area_type(("6", "13", "?", "战斗"))
    assert R._LAST_AREA_TYPE["type"] == "战斗"
    # 键不同才更新（同一区域不重复覆盖）
    R._remember_area_type(("6", "13", "?", "精英"))
    assert R._LAST_AREA_TYPE["type"] == "战斗", "同一 (cur,total) 不应被覆盖"
    R._remember_area_type(("7", "13", "?", "精英"))
    assert R._LAST_AREA_TYPE["type"] == "精英"

def test_advance_loop_source_uses_progress_key_everywhere():
    """结构闸门：推进循环里**每一处**「是否推进」都必须比较进度键（只看数字）。

    2026-12-10 20:22 实测：入口早退还在比原始键 ⇒ 区域名从「读不出」变「战斗」
    就 return True（9 秒假过区）。这里用源码断言防止再漏。
    """
    import re
    from pathlib import Path

    src = Path(_ROOT, "src", "sr_od", "app", "div_uni", "m7a_port", "runner.py").read_text(
        encoding="utf-8")
    i = src.index("def _advance_stage_loop(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert not re.search(r"if\s+k0\s+is\s+not\s+None\s+and\s+k\s*!=\s*k0", body), (
        "入口早退又用原始键比较了（会假过区）")
    assert "_pk_entry" in body, "入口早退必须用进度键"
    assert "_progress_key(" in body
