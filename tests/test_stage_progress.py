# -*- coding: utf-8 -*-
"""L4：**阶段键归一化检查** —— "位面"那个字不许进比较键。

由来（2026-11-29 20:1x，r96 实测假过区）：
  · 阶段行 OCR 会把「第二位面」读成「第工位面」「第丁位面」；
  · `_stage_key()` 返回 `(序号, 总数, 位面, 区域)`，而"是否过区"的判据是
    `advanced() = _stage_key() != key0`；
  · 于是同一状态下只要 OCR 把 `三` 读成 `工`，`!= key0` 就成立 ⇒ **误判"已过区"**，
    日志里表现为"直线走路 12 秒后报已过区，但阶段行一直没变"（r96 就是这样白转 125 秒）。

本测试锁死一件事：**位面字归一化**，即不同 OCR 读法必须得到同一个比较键。
它不关心界面显示（显示用 `_stage_text()` 的原文）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sr_od.app.div_uni.m7a_port import runner as R  # noqa: E402

#: 同一状态在 OCR 下的各种读法（位面字全部会乱）
SAME_STATE = [
    "(10/13)第三位面-奖励",
    "(10/13)第工位面-奖励",
    "(10/13)第丁位面-奖励",
    "10/13)第三位面-奖励",
    "(10/13)第□位面-奖励",
]


def test_progress_key_ignores_plane():
    keys = {R._progress_key(R._parse_stage(t)) for t in SAME_STATE if R._parse_stage(t)}
    assert len(keys) == 1, f"同一状态的进度键不一致：{keys}"


def test_stage_key_ignores_plane():
    """★ 这条是本次要防的：`_stage_key` 参与 `!= key0` 比较，位面字必须被归一化。"""
    planes = set()
    for t in SAME_STATE:
        k = R._parse_stage(t)
        if k is not None:
            planes.add(k[2])
    assert len(planes) == 1, (
        f"位面字没有被归一化，仍会随 OCR 抖动：{planes}。"
        "后果：`_stage_key() != key0` 会误判'已过区'（r96 假过区根因）"
    )


def test_real_progress_is_still_detected():
    a = R._parse_stage("(10/13)第三位面-奖励")
    b = R._parse_stage("(11/13)第三位面-首领")
    assert a and b
    assert R._progress_key(a) != R._progress_key(b), "真实推进必须能被识别"
