# -*- coding: utf-8 -*-
"""优化 #1（2026-12-23）：`_stage_key` 不再每步重复 auto 通道 OCR —— 同轮复用步前已读的阶段行文本。

背景（profile_run62，9 个走门步）：`_stage_key` 6 次/步 × 0.34 s = 2.05 s/步，全是 auto 通道对
同一行阶段行的重复 OCR —— 主循环每步开头已用我们帧的 `_stage_text_from_frame` 读过（text/key）。
改法：`_our_loop` → `flow_step_once(stage_text=text)` → `_flow_step_once_raw(stage_text=text)`；
**动作之前**的只读判据用 `_stage_key(stage_text)`，**动作之后**的读取仍走无参 `_stage_key()` 现读
（发过输入画面就变了，不能复用）。边界见 `_flow_step_once_raw` 的 docstring。

防再犯（本文件）：
  · 带 txt 的 `_stage_key/_area_needs_engage_first/_current_area_key` 不得触发 `_stage_text()` OCR；
  · `flow_step_once(stage_text=...)` 必须把参数透传给 `_flow_step_once_raw`；
  · `_our_loop` 两个调用点必须传 `stage_text=text`；
  · 源码守卫：`_flow_step_once_raw` 里**裸 `_stage_key()` 只允许剩 1 处**（动作后的 `_k_bt`）。
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

_STAGE = "（5/13）第二位面-战斗"


def _no_ocr():
    raise AssertionError("不该再走 _stage_text()（auto 通道 OCR）")


def test_stage_key_with_txt_skips_ocr(monkeypatch):
    """传了 txt 就只用它解析，绝不再调 `_stage_text()`。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_stage_text", _no_ocr)
    k = R._stage_key(_STAGE)
    assert k is not None
    assert k[0] == "5" and k[1] == "13" and "战斗" in k[3]


def test_area_helpers_accept_stage_text(monkeypatch):
    """`_area_needs_engage_first(stage_text)` / `_current_area_key(stage_text)` 不触发 OCR。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_stage_text", _no_ocr)
    assert R._area_needs_engage_first(_STAGE) is True
    assert R._current_area_key(_STAGE) == "5/13|战斗"


def test_flow_step_once_threads_stage_text(monkeypatch):
    """`flow_step_once(stage_text=...)` 把 stage_text 原样透传给 `_flow_step_once_raw`。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list = []
    monkeypatch.setattr(R, "_obs_begin", lambda: None)
    monkeypatch.setattr(R, "_obs_end", lambda: None)
    monkeypatch.setattr(R, "_frame_grab", lambda: None)
    monkeypatch.setattr(R, "_flow_step_once_raw", lambda **kw: calls.append(kw) or "stub-out")
    out = R.flow_step_once(stage_text=_STAGE)
    assert calls == [{"stage_text": _STAGE}], calls
    assert "stub-out" in out


def test_flow_step_once_default_none(monkeypatch):
    """不传（step.py / 影子 / 旧调用方）⇒ stage_text=None 透传 → 下游照旧现读。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    calls: list = []
    monkeypatch.setattr(R, "_obs_begin", lambda: None)
    monkeypatch.setattr(R, "_obs_end", lambda: None)
    monkeypatch.setattr(R, "_frame_grab", lambda: None)
    monkeypatch.setattr(R, "_flow_step_once_raw", lambda **kw: calls.append(kw) or "stub-out")
    R.flow_step_once()
    assert calls == [{"stage_text": None}], calls


def _code_only(src: str) -> str:
    """只留可执行代码行（去掉三引号 docstring 段落与 `#` 注释行），供源码守卫计数。"""
    import re as _re

    no_doc = _re.sub(r'""".*?"""', "", src, flags=_re.DOTALL)
    return "\n".join(ln for ln in no_doc.splitlines() if not ln.lstrip().startswith("#"))


def test_our_loop_passes_stage_text():
    """源码守卫：主循环的两处 `flow_step_once()` 都必须传 `stage_text=text`（别再裸调）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    src = _code_only(inspect.getsource(R._our_loop))
    assert src.count("flow_step_once(stage_text=text)") == 2
    assert "flow_step_once()" not in src


def test_seen_open_helpers_accept_stage_text(monkeypatch):
    """`_mark_door_seen_open(stage_text)` / `_door_seen_recently(stage_text)` 不触发 OCR。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_stage_text", _no_ocr)
    monkeypatch.setattr(R, "_FLOW_SEQ", 5, raising=False)
    monkeypatch.setattr(R, "_DOOR_SEEN_OPEN", {}, raising=False)
    R._mark_door_seen_open(_STAGE)
    assert R._DOOR_SEEN_OPEN.get("area") == "5/13|战斗"
    assert R._door_seen_recently(_STAGE) is True


def test_flow_seen_open_calls_pass_stage_text():
    """源码守卫：flow 里两处「刚见过睁眼门」调用必须带 stage_text（否则每走门步仍 1 次 OCR）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    src = _code_only(inspect.getsource(R._flow_step_once_raw))
    assert "_mark_door_seen_open(stage_text, box=" in src
    assert "_door_seen_recently(stage_text)" in src
    assert "_mark_door_seen_open()" not in src
    assert "_door_seen_recently()" not in src


def test_bare_stage_key_only_post_action():
    """源码守卫：`_flow_step_once_raw` 里裸 `_stage_key()` 只剩动作后的 `_k_bt` 那一处。

    动作前（`_our_loop` 已读过 text）的 6 处必须用 `_stage_key(stage_text)` / 传 stage_text，
    否则又会每次重 OCR（2.05 s/走门步）；动作后的 `_k_bt` 必须现读（发过输入画面变了）。
    """
    from sr_od.app.div_uni.m7a_port import runner as R

    src = _code_only(inspect.getsource(R._flow_step_once_raw))
    bare = [ln.strip() for ln in src.splitlines() if "_stage_key()" in ln]
    assert len(bare) == 1, bare
    assert "_k_bt = _stage_key()" in bare[0]
    assert src.count("_stage_key(stage_text)") >= 4
    assert "_area_needs_engage_first(stage_text)" in src
    assert "_current_area_key(stage_text)" in src
