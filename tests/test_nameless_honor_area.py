# -*- coding: utf-8 -*-
"""回归：`无名勋礼-点击空白处关闭` 的矩形必须覆盖**两种弹窗**（2026-12-14）。

事故（2026-12-13 04:15 实跑失败，素材：
`debug_shots/fail_capture/20261213-041542/frame_05_041542.png`）：

    [04:15:33] 点击奖励 -> 领取奖励 返回状态 无名勋礼-奖励-一键领取
    [04:15:35~41] 领取奖励 -> 领取奖励后 返回状态 **未知画面状态** ×4
    [04:15:41] 指令[无名勋礼] 执行失败 返回状态 未知画面状态

实测（同一帧跑项目 OCR）：
    获得物品      归一化(0.499, 0.160) ⇒ 1920 坐标 (959, 173)
    漫游指南      归一化(0.499, 0.574) ⇒ 1920 坐标 (959, 619)
    点击空白处关闭  归一化(0.499, 0.730) ⇒ 1920 坐标 **(959, 788)**

而当时区域矩形是 (864, 929)-(1063, 962) ⇒ **差 157px，匹配不到** ⇒ 4 次重试后判失败。
对照 `委托-点击空白处关闭` 用的是高条 (845,644)-(1067,958)，所以委托从没出过这个问题。

本文件把「两种弹窗的文本 y 坐标都必须落在矩形内」钉成断言。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
ASSETS = _ROOT / "assets" / "game_data" / "screen_info"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

AREA = "无名勋礼-点击空白处关闭"
#: 两种弹窗里「点击空白处关闭」的实测 y（1920x1080 逻辑坐标，x 都≈959）
TEXT_XY_BOTH = ((959, 788), (963, 945))


def _load(path: Path):
    yaml = pytest.importorskip("yaml")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _find_rect(data):
    """在 yml 数据里找该 area 的 pc_rect。"""
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("area_name") == AREA:
                return node.get("pc_rect")
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return None


@pytest.mark.parametrize("fname", ["phone_menu.yml", "_od_merged.yml"])
def test_rect_covers_both_popups(fname):
    data = _load(ASSETS / fname)
    rect = _find_rect(data)
    assert rect is not None, "%s 里找不到 %s" % (fname, AREA)
    x0, y0, x1, y1 = rect
    for tx, ty in TEXT_XY_BOTH:
        assert x0 <= tx <= x1, "%s：x=%d 不在矩形 x 范围 [%d,%d]" % (fname, tx, x0, x1)
        assert y0 <= ty <= y1, "%s：y=%d 不在矩形 y 范围 [%d,%d]" % (fname, ty, y0, y1)


@pytest.mark.parametrize("fname", ["phone_menu.yml", "_od_merged.yml"])
def test_rect_is_tall_not_thin(fname):
    """细条（高 < 100px）装不下两种弹窗 —— 这是事故的直接原因。"""
    rect = _find_rect(_load(ASSETS / fname))
    assert rect is not None
    height = rect[3] - rect[1]
    assert height >= 150, "%s：矩形高 %dpx 太矮（原来 33px ⇒ 漏了 y=788 那种弹窗）" % (fname, height)


def test_source_and_merged_are_consistent():
    """`phone_menu.yml` 与 `_od_merged.yml` 必须是同一矩形（否则改了源文件不生效）。"""
    a = _find_rect(_load(ASSETS / "phone_menu.yml"))
    b = _find_rect(_load(ASSETS / "_od_merged.yml"))
    assert a == b, "源 yml 与合并 yml 不一致：%r vs %r" % (a, b)
