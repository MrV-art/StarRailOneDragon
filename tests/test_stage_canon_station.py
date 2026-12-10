# -*- coding: utf-8 -*-
"""假过区回归：区域名带残字（战斗- / 战斗|）必须规范回关键词。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _key(s: str):
    from sr_od.app.div_uni.m7a_port import runner as R

    return R._parse_stage(R._norm_stage_text(s))


def test_station_trailing_junk_is_canonicalized():
    """2026-12-10 实测：战术退出重进后读到 `(6/13)第二位面-战斗-`，
    与 `(6/13)第二位面-战斗` 被判成不同区域 ⇒ 假「阶段推进成功」（进度一点没变）。
    """
    base = _key("(6/13)第二位面-战斗")
    assert base == ("6", "13", "?", "战斗")
    assert _key("(6/13)第二位面-战斗-") == base
    assert _key("(6/13)第二位面-战斗|") == base


def test_real_progress_still_distinguished():
    """真进度变化必须还能区分（不能为了修假过区把真过区也吃掉）。"""
    assert _key("(7/13)第二位面-战斗") != _key("(6/13)第二位面-战斗")
    assert _key("(6/13)第二位面-精英-") == ("6", "13", "?", "精英")


def test_garbled_station_still_rejected():
    """残读（战汇）仍必须判无效读，不许靠规范化硬认。"""
    assert _key("(6/13)第二位面-战汇") is None


def test_canon_is_stable_for_all_known_stations():
    """所有已知站点：尾部加残字后规范化结果不变。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    for k in R.STATION_KEYWORDS:
        assert R._canon_station(k + "-") == k
        assert R._canon_station(k) == k
