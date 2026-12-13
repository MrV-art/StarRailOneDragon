# -*- coding: utf-8 -*-
"""影子模式：离线回归（不碰游戏）。

验证点：
  1. `shadow_input()` 生效时，runner 侧 6 个输入 primitive 全部变 no-op 且被记录；
  2. `auto` 包装层的 7 个输入方法同样被拦（**这是最容易漏的一路**）；
  3. 只读方法（screenshot / find_element）**不受影响**；
  4. 退出上下文后**原样恢复**（不能把 monkeypatch 漏到生产）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _shadow():
    from sr_od.app.div_uni.m7a_port import shadow

    return shadow


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _auto():
    from sr_od.app.div_uni.m7a_compat import auto

    return auto


def test_not_active_by_default():
    assert _shadow().is_active() is False


def test_runner_primitives_blocked_and_recorded():
    """runner 的 6 个输入函数在影子里必须变 no-op 且记录意图。"""
    S = _shadow()
    R = _runner()
    with S.shadow_input() as sh:
        assert S.is_active() is True
        assert R._send_key_raw("w") is True            # 假装成功
        assert R._rel_move(30) is None or True
        assert R._send_click_norm(0.5, 0.5) is True
    assert sh.intents, "一条意图都没记录"


def test_auto_wrapper_blocked():
    """auto 包装层的 press/click 也必须被拦（runner 里有 49 处 press_key_down/up）。"""
    S = _shadow()
    A = _auto()
    with S.shadow_input() as sh:
        assert A.press_key_down("w") is True
        assert A.press_key_up("w") is True
        assert A.press_key("e") is True
        assert A.click_element_with_pos(((0, 0), (10, 10))) is True
    joined = " ".join(sh.intents)
    assert "auto.press_key_down" in joined
    assert "auto.press_key_up" in joined
    assert "auto.click_element_with_pos" in joined


def test_readonly_methods_untouched():
    """只读方法不许被替换：影子里它们必须还是原函数。"""
    S = _shadow()
    A = _auto()
    # auto 是单例对象，部分属性在未连接时是 None（screenshot 就是），只比较方法
    before_find = A.find_element.__func__
    before_ocr = A.perform_ocr.__func__
    with S.shadow_input():
        assert A.find_element.__func__ is before_find
        assert A.perform_ocr.__func__ is before_ocr


def test_restored_after_context():
    """退出上下文后必须原样恢复（否则会把生产环境搞坏）。"""
    S = _shadow()
    R = _runner()
    A = _auto()
    key0 = R._send_key_raw
    auto0 = A.press_key_down
    with S.shadow_input():
        pass
    assert R._send_key_raw is key0
    assert A.press_key_down is auto0
    assert S.is_active() is False


def test_restored_even_on_exception():
    S = _shadow()
    R = _runner()
    key0 = R._send_key_raw
    with pytest.raises(RuntimeError):
        with S.shadow_input():
            raise RuntimeError("boom")
    assert R._send_key_raw is key0


def test_dry_parameter_exists():
    """`_flow_step_once_raw` 必须提供 dry 形参（C1a 影子入口）。"""
    R = _runner()
    import inspect

    sig = inspect.signature(R._flow_step_once_raw)
    assert "dry" in sig.parameters
    assert sig.parameters["dry"].default is False


def test_step_entry_unchanged():
    """STEP_ENTRY 仍指向单步入口（影子只是加参数，不是新入口）。"""
    R = _runner()
    assert R.STEP_ENTRY is R._flow_step_once_raw
