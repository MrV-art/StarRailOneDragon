# -*- coding: utf-8 -*-
"""识别集汇总报告（tools/dbg/recog_report.py）的组定义守卫。

不用真的跑识别（那要几分钟）—— 只断言：
  ① GROUPS 里每一组都能找到 set 文件；
  ② 每组的 samples.json 存在且能被 load_samples 读出来；
  ③ 组名不重复。
运行报告：`python tools/dbg/recog_report.py`（全部组）/ `--only door,station`。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
if str(_REPO / "src") not in sys.path:
    sys.path.insert(0, str(_REPO / "src"))


def _mod():
    p = _REPO / "tools" / "dbg" / "recog_report.py"
    spec = importlib.util.spec_from_file_location("recog_report", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_groups_have_sets_and_samples():
    m = _mod()
    from sr_od.app.div_uni.m7a_port import recog_sets as RS

    names = [g[0] for g in m.GROUPS]
    assert len(names) == len(set(names)), names
    for name, sets_glob, samples in m.GROUPS:
        kind, specs = m.load_group(sets_glob)
        assert specs, "组 %s 没找到 set（%s）" % (name, sets_glob)
        assert kind in ("image", "text"), kind
        s = m.load_samples_any(samples)
        assert s, "组 %s 的样本为空（%s）" % (name, samples)
        assert any(x.get("truth") for x in s), "组 %s 的样本没有 truth" % name


def test_door_group_loads_only_door_sets():
    m = _mod()
    kind, specs = m.load_group("tests/data/sets/door_*.set.json")
    assert kind == "image"
    assert set(specs) == {"door_open", "door_closed"}, sorted(specs)
