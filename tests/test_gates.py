# -*- coding: utf-8 -*-
"""pytest 化的质量闸门（把 tools/dbg 下的自写脚本变成标准测试）。

运行：
    .venv\\Scripts\\python.exe -m pytest tests -q

为什么改成 pytest（2026-11-29，作者要求"插件化"）：
    · 自写脚本只能自己跑；pytest 是 Python 事实标准，IDE / pre-commit / CI 都能直接执行；
    · 每个文件/函数就是一个"插件"，加一个新闸门只需加一个 test_ 函数；
    · `-q` 输出可被 pre-commit 直接消费。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.is_file():
    PY = Path(sys.executable)

sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _run(rel_script: str) -> subprocess.CompletedProcess:
    """跑一个既有闸门脚本，返回结果。"""
    return subprocess.run(
        [str(PY), str(ROOT / rel_script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(ROOT),
    )


@pytest.mark.parametrize(
    "script",
    [
        "tools/dbg/latency_lint.py",      # 热循环里不许有昂贵调用
        "tools/dbg/stage_order_test.py",  # 战斗区：开怪必须早于走门
        "tools/dbg/enemy_detect_test.py",  # 名牌识别（模板 + OCR，3 正 2 负）
        "tools/dbg/hot_loop_test.py",     # 实时判据耗时上限
        "tools/dbg/advance_loop_test.py",  # 推进策略表
        "tools/dbg/loop_smoke.py",        # 主循环冒烟
    ],
)
def test_gate_passes(script: str) -> None:
    cp = _run(script)
    out = (cp.stdout or "") + (cp.stderr or "")
    assert cp.returncode == 0, f"{script} 失败：\n{out[-2000:]}"
