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


def test_is_world_no_longer_uses_bare_weimian():
    """旧路径的 is_world 不许再用裸 `'位面' in txt`。"""
    src = (_ROOT / "src/sr_od/app/div_uni/div_uni_auto.py").read_text(encoding="utf-8")
    assert "return ('位面' in txt) or ('状态效果' in txt)" not in src, \
        "is_world 仍是裸「位面」判据 ⇒ 模式选择页会被误判成局内"
    assert "IN_RUN_RE.search(txt)" in src, "is_world 没有复用 ui_flow 的唯一正则"


def test_wait_battle_back_in_area_uses_is_world():
    """wait_battle 的「已回到区域」也要走 is_world（同一判据）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/div_uni_auto.py").read_text(encoding="utf-8")
    assert "and ('位面' in txt or '状态效果' in txt)" not in src, \
        "wait_battle 里仍是裸「位面」判据"
    assert "if not in_battle(items) and is_world(items):" in src


def test_legacy_classify_table_not_bare():
    """旧 detect_state 的 in_area 特征表也不该只靠「位面」（说明性检查）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/div_uni_auto.py").read_text(encoding="utf-8")
    # 允许历史上其他地方的 '位面-' 形态，但 '位面' in txt 这种裸判据不许再新增
    bad = src.count("'位面' in txt")
    assert bad == 0, f"还有 {bad} 处裸「位面」判据"
