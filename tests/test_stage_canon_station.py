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


def test_garbled_station_keeps_digits_usable():
    """作者 2026-12-10 裁决：区域名读不出时**不丢整行**，进度只看数字。

    原来这里断言「战汇 ⇒ None」，但那样会把有效数字一起丢掉，导致
    过区判定把「读不出」当成「变了」而假过区。现在保留数字、区域名置空。
    """
    from sr_od.app.div_uni.m7a_port import runner as R

    k = R._parse_stage(R._norm_stage_text('(6/13)第二位面-战汇'))
    assert k is not None, '数字有效就不许丢整行'
    assert (k[0], k[1]) == ('6', '13')
    assert k[3] == '', '认不出的区域名要置空，不能瞎猜'

def test_canon_is_stable_for_all_known_stations():
    """所有已知站点：尾部加残字后规范化结果不变。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    for k in R.STATION_KEYWORDS:
        assert R._canon_station(k + "-") == k
        assert R._canon_station(k) == k
