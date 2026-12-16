# -*- coding: utf-8 -*-
"""护栏：「位面」二字不能当"在局内"的判据（2026-12-13 进场死循环根因）。

事故（16:15 实机）：
    差分宇宙**模式选择页**左下角有按钮「**位面**饰品提取」（OCR conf 0.99）
    ⇒ 旧 `is_world()` 写的是 `'位面' in txt` ⇒ 把模式选择页判成 `in_area`
    ⇒ `run()` 跳过「模式选择」分支 ⇒ 去点别处的「继续进度」
    ⇒ 弹「非本周进度」⇒ 确认 ⇒ 暂停面板 ⇒ 暂离 ⇒ 大世界 ⇒ 按 F 重进 ⇒ 又误判 ⇒ **死循环**。

正确判据（唯一实现）：`ui_flow.IN_RUN_RE = [(（]\\d+/\\d+[)）]|位面-` ——
必须看到 `(9/13)` 或 `位面-` 这种真·进度行形态。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for p in (str(_ROOT / "src"), str(_ROOT / "src" / "sr_od" / "app" / "div_uni")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _uf():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


#: 真机帧里出现过的"含位面但不是局内"的屏（模式选择页）
FALSE_POSITIVE_TEXTS = [
    "差分宇宙|模式选择|周期演算|进行中|已过期|结束并结算|继续进度|位面饰品提取",
]


@pytest.mark.parametrize("txt", FALSE_POSITIVE_TEXTS)
def test_in_run_re_rejects_weimian_button(txt):
    """「位面饰品提取」不许命中 in_run 正则。"""
    assert _uf().IN_RUN_RE.search(txt) is None


def test_in_run_re_accepts_real_stage_line():
    for txt in ("(9/13)第二位面-首领", "（1/13）第一位面-战斗", "位面-事件", "第二位面-首领"):
        assert _uf().IN_RUN_RE.search(txt) is not None, txt


