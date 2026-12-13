# -*- coding: utf-8 -*-
"""护栏：legacy 进场**不许点结算**、过期存档必须「继续进度」。

两条来自 2026-12-10/13 的真实事故（都是我自己写的旧代码）：

1. 2026-12-13：`enter_divergent` 遇到「存档非本周演算进度」点**取消** ⇒ 回模式选择
   ⇒ 外层再点「继续进度」⇒ **无限循环**（3 分钟 5 次），一条龙永远进不去局内。
2. 2026-11-09 的原始设计：过期存档「结束并结算 → 确认 → 分析报告 → 返回主界面」——
   这会把整局进度清空，违反作者 2026-12-10 的铁律「任何自动路径都不许点结束并结算」。

本测试用**源码结构断言**钉住这两条（不改行为，只防回退）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni" / "div_uni_auto.py"


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def _block(text: str, start_pat: str, lines: int = 8) -> str:
    """取匹配行起的若干行（用来检查某个分支里到底点了什么）。"""
    m = re.search(start_pat, text)
    if not m:
        return ""
    start = text.rfind("\n", 0, m.start()) + 1
    return "\n".join(text[start:].splitlines()[:lines])


def test_expired_save_clicks_confirm_not_cancel():
    """「非本周演算进度」分支必须点「确认」；**不许点「取消」**。"""
    text = _src()
    blk = _block(text, r"if '非本周演算进度' in joined:")
    assert blk, "找不到「非本周演算进度」分支"
    assert "确认" in blk, "该分支没有点「确认」（继续进度）"
    # 允许注释里提「取消」解释历史，但不许有 click_txt('取消')
    assert "click_txt('取消')" not in blk and 'click_txt("取消")' not in blk, \
        "该分支仍在点「取消」⇒ 会无限循环"


def test_settlement_confirm_is_refused():
    """「确定结算奖励并重置」分支必须拒绝（return False），不许点确认。"""
    text = _src()
    blk = _block(text, r"if '确定结算奖励并重置' in joined:", lines=6)
    assert blk, "找不到该分支"
    assert "return False" in blk, "该分支必须报失败，不许继续点"
    assert "click_txt('确认')" not in blk, "该分支仍在点「确认」⇒ 会真的结算"


def test_report_page_clicks_back_to_world():
    """★ 2026-12-14 作者裁决 A：13/13 打完后**进门即自动结算**（不需要暂停面板那套），
    结算报告页的正解是点「返回主界面」；仍**绝不点「结束并结算」**。"""
    text = _src()
    blk = _block(text, r"if '分析报告' in joined or '探索成功' in joined:", lines=8)
    assert blk, "找不到结算报告页分支"
    assert "返回主界面" in blk, "报告页必须点「返回主界面」"
    assert "结束并结算" not in blk.replace("绝不点「结束并结算」", ""), \
        "报告页分支里不许出现点击「结束并结算」"


def test_end_and_settle_never_clicked_in_enter():
    """`enter_divergent` 里不许出现 click 型「结束并结算」调用。"""
    text = _src()
    m = re.search(r"def enter_divergent\(.*?(?=\ndef )", text, re.S)
    assert m, "找不到 enter_divergent"
    body = m.group(0)
    for bad in ("click_txt('结束并结算')", 'click_txt("结束并结算")',
                "click_text('结束并结算')", 'click_text("结束并结算")'):
        assert bad not in body, f"enter_divergent 里出现了 {bad}"


def test_existing_guard_still_present():
    """2026-12-10 既有护栏的**意图**（永不点结算）不许被删 —— 但语义已按 12-13 A 裁决放宽。"""
    text = _src()
    assert "任何自动路径都不许点「结束并结算」" in text, "12-10 的护栏注释被删了"
    assert "绝不点结算" in text or "不点它" in text, "缺少「不点结算」的明确说明"

def test_settle_presence_is_not_fatal():
    """「结束并结算」出现在屏幕上**不许直接失败**（暂停面板正常带这两个字）。

    2026-12-13 15:51 事故：点「继续进度 → 确认」后回到局内暂停面板，
    面板文本是「…|暂离|结束并结算|…」⇒ 旧写法 return False ⇒ 进场 rc=4 失败。
    正确语义：永不点击，但有「暂离」就走暂离。
    """
    text = _src()
    blk = _block(text, r"if '结束并结算' in joined:", lines=10)
    assert blk, "找不到「结束并结算」分支"
    assert "暂离" in blk, "该分支必须识别暂停面板（有暂离）并走暂离"
    # 该分支里不许再出现「一刀切返回失败」（12-13 之前就是它把正常进局判死）
    assert "return False" not in blk, "该分支仍在 return False ⇒ 暂停面板会被判成危险"
    assert "结束并结算')" not in blk.replace("if '结束并结算' in joined:", ""), \
        "该分支里出现了点击「结束并结算」的调用"
