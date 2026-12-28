# -*- coding: utf-8 -*-
"""差分宇宙大厅左下角 **本周模拟宇宙积分** 读数（只观测，不点击）。

作者 2026-12-14（原话）：
    「看到左下角这个标志了吗」→「**这个标志是可以点的，点了会跳到领取每周奖励**」

画面实测（`tests/data/du_home_weekly_capped.png`，1920 归一化）：
    · 上一条：`本期剩余时间：3小时40分钟`
    · 下一条：星形徽章图标 + **18000 / 18000** + 右上红点感叹号（= 已达上限）

本期做法（作者裁决 A）：**只读 + 记日志**，不自动点。
    点击它的后续流程（领取每周奖励）等作者另行裁决再接。
"""
from __future__ import annotations

import re

from sr_od.app.div_uni.m7a_compat import log

#: 左下角那块区域的归一化 ROI（x, y, w, h）——实测积分条在 y≈0.86~0.92、x≈0.02~0.28
WEEKLY_SCORE_ROI = (0.00, 0.82, 0.32, 0.13)

#: 数字形态：`18000/18000`（OCR 常见 `18000 / 18000`、`18000|18000`）
#: ★ 2026-12-28：左右都允许 1 位 —— 周一 04:00 周重置后本周积分是「0/18000」，
#:   旧写法 `(\d{2,6})…(\d{2,6})` 匹配不上 ⇒ 读成 (0,0)「读不到」⇒ `_run_weekly` 走 fail-open，
#:   且 `_unreadable_here=True` 让它打一局就直接 return、不再复查积分（应连打到 18000）。
_SCORE_RE = re.compile(r"(\d{1,6})\s*[/|｜]\s*(\d{1,6})")


def _rows_in_roi(rows, roi):
    x, y, w, h = roi
    return [(t, rx, ry) for (t, rx, ry) in rows if x <= rx <= x + w and y <= ry <= y + h]


def read_weekly_score(rows=None) -> tuple[int, int]:
    """返回 ``(当前积分, 上限)``；读不到返回 ``(0, 0)``。

    ★ 只依赖**已经算好的 OCR 行**（调用方传 `_ocr_frame_norm()` 的结果），本函数不自己截图/OCR。
    """
    if rows is None:
        from sr_od.app.div_uni.m7a_port import runner

        rows = runner._ocr_frame_norm()          # noqa: SLF001
    for txt, _rx, _ry in _rows_in_roi(rows or [], WEEKLY_SCORE_ROI):
        m = _SCORE_RE.search((txt or "").replace(" ", ""))
        if m:
            return int(m.group(1)), int(m.group(2))
    return 0, 0


def is_weekly_capped(rows=None) -> bool:
    """本周积分是否已满（`cur >= total` 且 total 合理）。"""
    cur, total = read_weekly_score(rows)
    return 0 < total and cur >= total


def describe(rows=None) -> str:
    """一行日志：``本周积分=18000/18000（已满）``。"""
    cur, total = read_weekly_score(rows)
    if not total:
        return "本周积分：读不到"
    tail = "（**已满**，点击该标志可领取每周奖励）" if cur >= total else ""
    return "本周积分=%d/%d%s" % (cur, total, tail)


def log_once(rows=None) -> str:
    """读一次并记日志（调用方负责"只记一次"）。"""
    txt = describe(rows)
    if "已满" in txt:
        log.info("差分宇宙总览：%s", txt)
    else:
        log.debug("差分宇宙总览：%s", txt)
    return txt
