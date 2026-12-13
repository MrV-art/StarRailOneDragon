# -*- coding: utf-8 -*-
"""回归：`tools/run_daily.py` 必须能取到**真结果**（不是"有没有启动"）。

事故（2026-12-11 04:08，「168 秒假成功」）：
    [ERROR] 指令[ 进入游戏 ] 执行失败 返回状态 未识别到祝福
    [ERROR] 指令[ 一条龙 ] 执行失败 返回状态 未识别到祝福
    === 一键长草结束：ok=True ===          ← 连游戏都没进去，却报成功
外层只看退出码 ⇒ 那天记成 ✅，耗时 2.8 分钟（=168 秒）。

根因：`ctx.run_context.run_application()` 的返回值是「有没有成功启动」，
docstring 原话 `Returns: bool: 是否成功启动运行（不关心运行结果）`。

本文件钉住三件事：
  1. `_run_application_with_result()` 存在，且以 `OperationResult.success` 为准；
  2. 默认**仍走旧路径**（`OD_VERDICT_FROM_RESULT` 未设时行为不变）——换成开关 + 旧默认；
  3. 异常/未就绪/未注册都必须返回 False（不谎报成功）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
SRC = _ROOT / "tools" / "run_daily.py"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _src() -> str:
    return SRC.read_text(encoding="utf-8")


def test_helper_exists_and_uses_operation_result():
    src = _src()
    assert "def _run_application_with_result(" in src
    assert 'getattr(op_result, "success", False)' in src
    assert "app.execute()" in src


def test_default_keeps_old_path():
    """开关默认关：不改既有行为（换成开关 + 旧默认）。"""
    src = _src()
    assert 'os.environ.get("OD_VERDICT_FROM_RESULT", "0")' in src
    i = src.index('if os.environ.get("OD_VERDICT_FROM_RESULT", "0") == "1":')
    tail = src[i:i + 900]
    assert "run_context.run_application(" in tail, "默认路径必须还是 run_application"
    assert "一键长草结束：ok=" in tail


def test_failures_never_report_success():
    src = _src()
    i = src.index("def _run_application_with_result(")
    body = src[i:i + 2600]
    for bad in ("上下文未就绪", "未注册", "get_application 返回 None", "start_running 失败", "执行异常"):
        assert bad in body, "缺少失败分支：%s" % bad
        # 每个失败分支都必须 return False
    assert body.count("return False,") >= 5, "失败分支必须都 return False"


def test_real_helper_behaviour_with_stubs():
    """用桩验证：OperationResult.success=False ⇒ 返回 (False, 原因)。"""
    import importlib.util
    import types

    spec = importlib.util.spec_from_file_location("run_daily_probe", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # 只加载函数定义，__main__ 不执行

    class _Result:
        success = False
        status = "未识别到祝福"

    class _App:
        def execute(self):
            return _Result()

    class _RC:
        def is_app_registered(self, _id):
            return True

        def get_application(self, *_a):
            return _App()

        def start_running(self):
            return True

        def stop_running(self):
            return True

    ctx = types.SimpleNamespace(ready_for_application=True, run_context=_RC())
    ok, detail = mod._run_application_with_result(ctx, "one_dragon", 1)
    assert ok is False
    assert "未识别到祝福" in detail
