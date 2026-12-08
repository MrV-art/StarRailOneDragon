# -*- coding: utf-8 -*-
"""两条"按钮点击"护栏（2026-12-08 作者要求补的测试）。

## 由来

作者连问三次才让我看清：这些坑**以前都修过**，我却在新建的 ``ui_flow.py`` 里重犯。

1. **点到正文里的同名文字**（2026-11-28 修过）：提示框正文是
   「…，**确定**继续进度吗？」，按钮是「取消 / 确认」。全屏 OCR 找「确定」会命中正文，
   点下去没反应**却返回 True** ⇒ 主循环以为点到了，静默空转。
   既有实现 ``runner._find_text_pos(target, min_y=0.45)`` 就是为这个加的「只在下半屏找按钮」。

2. **兜底路径绕过了主路径的约束**：``entry._click_text`` 在脱离 app 上下文时会抛异常，
   我给它加了个「自己 OCR 再点」的兜底 —— 兜底只学了"能点"，没学"只在下半屏点"，
   等于 fallback 把不变量给降级了。

本文件把这两条钉成断言：

* ``test_no_fullscreen_click_without_crop``：无裁剪区的键（如 ``confirm``）在全屏
  找不到按钮时，**必须拒绝点击**，且**不许**调用全屏 ``ocr_find``；
* ``test_reuses_project_bottom_half_finder``：``ui_flow`` 必须复用项目既有的下半屏查找
  （``runner._find_text_pos``），不许再写第四份实现；常量 ``_BOTTOM_MIN_Y`` 必须与既有实现一致。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _ui_flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def test_bottom_min_y_matches_project_convention():
    """下半屏阈值必须和既有实现（runner._find_text_pos 的 min_y=0.45）一致。"""
    import inspect

    from sr_od.app.div_uni.m7a_port import runner

    sig = inspect.signature(runner._find_text_pos)  # noqa: SLF001
    assert sig.parameters["min_y"].default == _ui_flow()._BOTTOM_MIN_Y  # noqa: SLF001


def test_no_fullscreen_click_without_crop(monkeypatch):
    """无裁剪区的键：下半屏找不到就必须拒绝，绝不退回全屏 OCR 点击。

    这条正是 2026-12-08 04:0x 的实机 bug：点「确认」返回 True 但弹窗没动。
    """
    flow = _ui_flow()

    # 「confirm」在 entry.TEXTS 里没有裁剪区 —— 它就是危险键
    texts, crop = flow.E.TEXTS["confirm"]
    assert crop is None, "本测试假定 confirm 没有裁剪区；TEXTS 变了要同步改测试"

    fullscreen_calls = []

    class _FakeDU:
        @staticmethod
        def ocr_find(*args, **kwargs):                   # 全屏找（本轮不许被调用）
            fullscreen_calls.append((args, kwargs))
            return (960, 100)                            # 故意返回正文位置

        @staticmethod
        def click_phys(*args, **kwargs):
            fullscreen_calls.append(("click_phys", args))

    monkeypatch.setattr(flow, "_find_text_bottom", lambda *_a, **_k: None)
    monkeypatch.setattr(flow, "_du_module", lambda: _FakeDU, raising=False)

    from sr_od.app.div_uni.m7a_port import runner

    monkeypatch.setattr(runner, "_find_text_pos", lambda *_a, **_k: None, raising=False)

    def _boom(*_a, **_k):
        raise RuntimeError("app 上下文缺失（模拟 standalone）")

    monkeypatch.setattr(flow.E, "_click_text", _boom)

    ok = flow._click_text_phys("confirm")                # noqa: SLF001

    assert ok is False, "无裁剪区的键在下半屏找不到时必须返回 False（不能谎报成功）"
    assert fullscreen_calls == [], f"不许调用全屏 OCR 点击，实际调用：{fullscreen_calls}"


def test_reuses_project_bottom_half_finder(monkeypatch):
    """ui_flow 必须复用 runner 的下半屏查找，不许再写第四份实现。"""
    flow = _ui_flow()
    from sr_od.app.div_uni.m7a_port import runner

    used = {}

    def _fake_find(target, min_y=0.45):
        used["target"] = target
        used["min_y"] = min_y
        return (1234, 567)                               # 命中按钮（**标准坐标**）

    monkeypatch.setattr(runner, "_find_text_pos", _fake_find, raising=False)
    monkeypatch.setattr(flow, "_find_text_bottom", lambda *_a, **_k: None)

    clicked = {}

    class _FakeDU:
        @staticmethod
        def screenshot():                                # 标准→物理换算需要尺寸
            import numpy as np

            return np.zeros((2160, 3840, 3), dtype="uint8")

        @staticmethod
        def click_phys(x, y, settle=0.0):
            clicked["xy"] = (x, y)

    monkeypatch.setattr(flow, "_du_module", lambda: _FakeDU, raising=False)

    ok = flow._click_text_phys("leave")                  # noqa: SLF001

    assert ok is True, "runner 找到按钮后应当点击成功"
    assert used.get("target"), "应当把按钮文字交给 runner._find_text_pos"
    # 标准 (1234,567) 在 3840x2160 屏上 → 物理 (2468,1134)
    assert clicked.get("xy") == (2468, 1134), f"应按标准→物理换算后点击，实际：{clicked}"
