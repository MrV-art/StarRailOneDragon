# -*- coding: utf-8 -*-
"""测试的**实机状态隔离**（2026-12-18 作者：「这个也是一个值得处理的流程化问题」）。

事故（2026-12-18 14:1x）：`test_center_sign.py` 用假门 + 假鼠标跑真函数
`_rotate_feature_to_center`，断言「6 轮内收敛进死区」。但真函数内部：

    _st_key = _current_area_key() or (_stage_text() or "unknown")     # runner.py:3431

`_current_area_key()` 读的是**实时屏幕**（游戏此刻停在 `(12/20)第二位面-商店`），
再从**实机** `debug/runtime_state.json` 查到今天那次实机过冲留下的
`"12/20|商店": {"prev_err": -141, "scale": 0.25}`
⇒ 每步只转 1/4（want_px 164*0.55*0.25≈23px 而不是 90px）⇒ 2 轮（iter_cap=2）不可能收敛
⇒ 假失败。**测试本身没回归，是测试被实机状态毒了。**

⇒ 规则：**测试不得读/写实机 `debug/runtime_state.json`**。
   这里 autouse 把 `_runtime_state_path` 指到每个用例自己的 tmp 目录，并清掉进程内缓存
   （`_OVERSHOOT` / `_OVERSHOOT_LOADED`），这样「同一份测试在游戏停在哪个界面都该同样结果」。
   用例自己要再改 `_runtime_state_path`（已经有不少这么做的）也没问题。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


@pytest.fixture(autouse=True)
def _isolate_runtime_state(monkeypatch, tmp_path):
    """每个测试：runtime_state.json 指到 tmp；清居中学习缓存。"""
    try:
        from sr_od.app.div_uni.m7a_port import runner as R
    except Exception:            # noqa: BLE001 - 收集期就失败的测试不该被这里影响
        yield
        return
    p = tmp_path / "runtime_state.json"
    if hasattr(R, "_runtime_state_path"):
        monkeypatch.setattr(R, "_runtime_state_path", lambda: p, raising=False)
    if hasattr(R, "_OVERSHOOT"):
        R._OVERSHOOT.clear()
    if hasattr(R, "_OVERSHOOT_LOADED"):
        R._OVERSHOOT_LOADED = False
    yield
    try:
        if hasattr(R, "_OVERSHOOT"):
            R._OVERSHOOT.clear()
        if hasattr(R, "_OVERSHOOT_LOADED"):
            R._OVERSHOOT_LOADED = False
    except Exception:            # noqa: BLE001
        pass


@pytest.fixture(autouse=True)
def _isolate_evidence_and_input(monkeypatch, tmp_path):
    """★ 2026-12-29 事故：pytest（含每次 git commit 的 pre-commit 钩子）跑测试会把**测试帧写进真实
    `debug/frames`**（17:04 & 17:23 两次「同一秒 7 条 `choice:click_card`」就是测试写的——seq 冲突、
    混进当天真存证、帧号重复）；个别用例还会走真 `click_phys` 对真游戏发 SendInput
    （17:26 一条 `input x=1920,y=1080`）。⇒ 每个测试：evidence 目录指到 tmp；输入原语换空操作。
    （按帧/按选中判据的测试自己 monkeypatch `click_phys`/`_sendinput_left_click` 的照旧覆盖。）
    """
    try:
        from sr_od.app.div_uni.m7a_port import evidence as E
        monkeypatch.setattr(E, "FRAMES", tmp_path / "frames")
        monkeypatch.setattr(E, "KEEP", tmp_path / "frames" / "_keep")
    except Exception:            # noqa: BLE001
        pass
    try:
        from sr_od.app.div_uni.m7a_compat import frame_ops as F
        monkeypatch.setattr(F, "_sendinput_left_click", lambda *a, **k: True, raising=False)
        monkeypatch.setattr(F, "_sendinput_move_abs", lambda *a, **k: 1, raising=False)
        monkeypatch.setattr(F, "_send_mouse_input", lambda *a, **k: 1, raising=False)
        monkeypatch.setattr(F, "_ensure_foreground", lambda *a, **k: True, raising=False)
    except Exception:            # noqa: BLE001
        pass
    yield
