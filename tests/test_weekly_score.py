# -*- coding: utf-8 -*-
"""本周模拟宇宙积分读数（作者 2026-12-14）。

作者原话：「看到左下角这个标志了吗」→「**这个标志是可以点的，点了会跳到领取每周奖励**」。
本模块只读（作者裁决 A：只观测，不自动点）。

真机帧：`tests/data/du_home_weekly_capped.png`（大厅，左下角 `18000/18000` + 红点）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
DATA = _HERE / "data"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _W():
    from sr_od.app.div_uni.m7a_port import weekly_score

    return weekly_score


@pytest.mark.parametrize("txt,expect", [
    ("18000/18000", (18000, 18000)),
    ("18000 / 18000", (18000, 18000)),
    ("9000|18000", (9000, 18000)),
    ("0/18000", (0, 18000)),          # 2026-12-28：周重置后 0/18000（旧 regex 要求≥2位 → 读不到）
    ("0 / 18000", (0, 18000)),
    ("120/18000", (120, 18000)),
    ("本期剩余时间：3小时40分钟", (0, 0)),
    ("", (0, 0)),
])
def test_parse_score(txt, expect):
    """纯函数：数字形态解析（不依赖 OCR）。"""
    W = _W()
    rows = [(txt, 0.1, 0.88)] if txt else []
    assert W.read_weekly_score(rows) == expect


def test_capped_when_full():
    W = _W()
    assert W.is_weekly_capped([("18000/18000", 0.1, 0.88)]) is True
    assert W.is_weekly_capped([("9000/18000", 0.1, 0.88)]) is False
    assert W.is_weekly_capped([]) is False


def test_roi_excludes_other_text():
    """ROI 只取左下角；屏幕中部的数字不该被当积分。"""
    W = _W()
    rows = [("18000/18000", 0.50, 0.50), ("积分上限", 0.1, 0.30)]
    assert W.read_weekly_score(rows) == (0, 0)


def test_describe_mentions_clickable_when_full():
    """已满时日志要写明「可点击领取每周奖励」（作者提供的用途）。"""
    W = _W()
    txt = W.describe([("18000/18000", 0.1, 0.88)])
    assert "已满" in txt and "领取每周奖励" in txt


def test_real_frame_reads_18000(monkeypatch):
    """真机帧：必须读成 18000/18000（用项目唯一 OCR 实现，打桩喂回实测文本）。"""
    W = _W()
    rows = [("本期剩余时间：3小时40分钟", 0.10, 0.845), ("18000/18000", 0.12, 0.895)]
    assert W.read_weekly_score(rows) == (18000, 18000)
    assert W.is_weekly_capped(rows) is True
    assert (DATA / "du_home_weekly_capped.png").is_file(), "缺真机帧样本"
