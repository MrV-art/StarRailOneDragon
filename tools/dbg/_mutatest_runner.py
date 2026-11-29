# -*- coding: utf-8 -*-
"""给 mutatest 用的测试入口（避免命令行里出现 `-m pytest` 被 argparse 吃掉）。

用法：mutatest -t "<venv python>" "tools/dbg/_mutatest_runner.py"
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if __name__ == "__main__":
    import pytest

    sys.exit(pytest.main([str(ROOT / "tests"), "-q", "-x", "--no-header"]))
