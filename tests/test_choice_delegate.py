# -*- coding: utf-8 -*-
"""「选择类面板」只许有**一套实现**（2026-12-15 作者裁决：做）。

背景（实机 2026-12-15 19:24 / 19:44 / 19:45）：
  连续跑里 `选择奇物` 四次都打印「未检测到优先可选项，默认选择中间的奇物」——
  没选到「图鉴未收集」的那张。原因：`_our_loop` 面板链的 `self.check_title()` 走的是
  M7A 旧移植（`divergent_universe.process_relic_selection`，用 `new_relic.png` 模板 0.9 阈值），
  而单步走的是 `_handle_choice_page` → `ui_flow.pick_choice` → `choice.pick_card`
  （2026-12-09 定的「黄标=图鉴未收集」唯一实现 mark_tier）。
  `choice.py` 注释写明：4.7 圆标黄像素太少 / 老版模板匹配不上 —— 旧判据就是被淘汰的那个。

修：`check_title()` 分发出去的 5 个选择类入口，统一委托给新实现：
  process_blessing / process_relic_selection / process_equation / process_wish → runner._handle_choice_page
  process_mask → ui_flow._act(("pick_mask",))
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

DIVU = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "divergent_universe.py"


def _src() -> str:
    return DIVU.read_text(encoding="utf-8")


def test_choice_methods_delegate_to_ui_flow():
    """选择祝福/奇物/方程/奇迹 都必须委托 runner._handle_choice_page（ui_flow.pick_choice）。"""
    src = _src()
    for name in ("process_blessing", "process_relic_selection", "process_equation", "process_wish"):
        i = src.index("def %s(" % name)
        j = src.index("\n    def ", i + 10)
        body = src[i:j]
        assert "_handle_choice_page()" in body, f"{name} 必须委托新实现"
        # 旧 M7A 模板判据不许再留在这些入口
        assert "new_blessing.png" not in body and "new_relic.png" not in body, name
        assert "默认选择中间" not in body, f"{name} 不许再「默认中间」"


def test_mask_delegates_to_pick_mask():
    src = _src()
    i = src.index("def process_mask(")
    j = src.index("\n    def ", i + 10)
    body = src[i:j]
    assert '("pick_mask",)' in body, "面具要走 ui_flow 的 pick_mask（唯一实现）"


def test_gate_21_scans_self_check_calls():
    """闸门 ㉑ 白名单必须把 `self.check_*` 也扫进去（否则旧面板链又能偷偷长出来）。"""
    g = (ROOT / "tools" / "dbg" / "step_equivalence_gate.py").read_text(encoding="utf-8")
    assert '"check_"' in g, "前缀要含 check_"
    assert '"check_title"' in g, "check_title 要登记进 PRE_LOOP_ALLOW"
