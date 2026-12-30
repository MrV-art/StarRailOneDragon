# -*- coding: utf-8 -*-
"""宝箱 F 提示白名单回归（财富区「贵重战利品」）。

事故 2026-12-13 20:0x：财富区(11/13) 的宝箱，走近到第 4 步才出现
`F 提示='贵重战利品'`，而白名单只有「战利品 / 事件 / 随意门 / 结束 / 退出」。

M7A 的等价做法（distinctive）：**不识别宝箱本体**，只在当前视野里
`find_interact_prompt()` + 区域 OCR「战利品 / 混沌药箱」⇒ 按 F。
它也没有"宝箱在侧面就转过去"的逻辑（写死的 a/d/w 蒙着走是找门用的）。
所以我们也走同一条路：白名单补词即可，不做宝箱模板。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def test_chest_words_are_excluded():
    """2026-12-30（作者）：不识别宝箱 —— 战利品/贵重战利品 不在 F 白名单里。"""
    wl = _R().F_PRESS_WHITELIST
    for w in ("战利品", "贵重战利品"):
        assert w not in wl, f"白名单不该再有 {w}"
    assert "混沌药箱" in wl


def test_loot_is_not_pressable():
    R = _R()
    assert R._should_press_f("贵重战利品") is False
    assert R._should_press_f("战利品") is False
    # 其它白名单仍按
    assert R._should_press_f("随意门") is True
    assert R._should_press_f("事件") is True
    assert R._should_press_f("结束") is True
    assert R._should_press_f("混沌药箱") is True


def test_non_interactable_is_rejected():
    """没有 F 提示 / 装饰文字不该被当成可交互。"""
    R = _R()
    for bad in ("", "差分宇宙", "积分奖励", "查看祝福与方程"):
        assert R._should_press_f(bad) is False, f"{bad!r} 不该按 F"


def test_no_chest_template_required():
    """作者裁决：不做宝箱模板（M7A 也不做）。模板文件不该再存在。"""
    tpl = _ROOT / "assets" / "m7a" / "images" / "event_ui" / "chest_wealth.png"
    assert not tpl.exists(), "宝箱模板应已删除（判据走 F 提示白名单）"


def test_chest_samples_kept():
    """真机样本帧要留在回归素材里（远/中/近三档）。"""
    for name in ("chest_wealth_far.png", "chest_wealth_mid.png", "chest_wealth_near.png"):
        assert (_HERE / "data" / name).is_file(), f"缺样本 {name}"
