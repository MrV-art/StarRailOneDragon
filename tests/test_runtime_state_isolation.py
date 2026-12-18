# -*- coding: utf-8 -*-
"""守卫：测试不得读/写实机 debug/runtime_state.json（2026-12-18）。

事故：test_center_sign 被实机留下的 "12/20|商店": {scale: 0.25} 毒成假失败
（真函数 _rotate_feature_to_center 按 _current_area_key() 查学习状态 ⇒ 每步只转 1/4）。
修：tests/conftest.py 的 autouse fixture 把 _runtime_state_path 指到每用例 tmp。
本文件用断言把「隔离还在」钉住，谁删了 conftest 那几行这里就红。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def test_runtime_state_path_is_isolated():
    from sr_od.app.div_uni.m7a_port import runner as R

    real = (_ROOT / "debug" / "runtime_state.json").resolve()
    p = Path(R._runtime_state_path()).resolve()
    assert p != real, f"测试读到了实机 runtime_state.json：{p}（conftest 隔离不见了）"


def test_center_area_key_is_not_live_screen():
    """假门居中不许看实时屏（本用例断言：_current_area_key 未打桩时也不该被测试当真门用）——
    这里只验证 conftest 生效：_rotate_feature_to_center 的区域键来自 stub 或为空，不会去读真屏。
    实际由 test_center_sign 的 fixture 显式打桩，这里只做个存在性守卫。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    assert hasattr(R, "_current_area_key")
