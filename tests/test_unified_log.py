# -*- coding: utf-8 -*-
"""2026-12-31（作者：「日志不要东一块西一块，统一一个地方记录，都记下来」）。

统一日志文件 `.log/div_uni.log`：m7a_compat 的 flow 每步结论/入口/门态、
dbg.decide 决策、receipt 回执、动作存证摘要、OneDragon 应用日志（attach_app_log）。
之前：flow 只走 stderr（这轮 00:46 那段就丢了）、决策只在 hud json、动作在 index.jsonl。
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

SRC = _ROOT / "src" / "sr_od" / "app" / "div_uni"


def test_default_log_file_is_unified():
    from sr_od.app.div_uni.m7a_compat.log import default_log_file

    p = Path(default_log_file())
    assert p.name == "div_uni.log" and p.parent.name == ".log"
    assert p.parent.parent == _ROOT


def test_logger_writes_unified_file(tmp_path):
    from sr_od.app.div_uni.m7a_compat.log import Logger

    f = tmp_path / "div_uni.log"
    lg = Logger(name="sr_od.m7a_unilog_test", log_file=str(f))
    lg.info("hello unified log")
    lg.info("flow#1 测试结论")
    text = f.read_text(encoding="utf-8")
    assert "hello unified log" in text and "flow#1 测试结论" in text


def test_module_logger_defaults_to_unified_file():
    from sr_od.app.div_uni.m7a_compat import log as L

    if not __import__("os").environ.get("SR_OD_M7A_LOG_FILE"):
        assert str(L.log_file).replace("\\", "/").endswith(".log/div_uni.log")
    hs = [h for h in L._logger.handlers if hasattr(h, "baseFilename")]
    assert hs, "m7a_compat 的 log 没有文件 handler（flow 结论落不了盘）"


def test_attach_app_log_idempotent():
    from sr_od.app.div_uni.m7a_compat.log import attach_app_log

    od = logging.getLogger("OneDragon")
    attach_app_log()
    attach_app_log()
    hs = [h for h in od.handlers if getattr(h, "_divuni_unified", False)]
    assert len(hs) == 1


def test_runner_no_bare_print():
    """runner 里不许再裸 print（统一走 log.info → .log/div_uni.log）。"""
    src = (SRC / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    for i, line in enumerate(src.splitlines(), 1):
        code = line.split("#", 1)[0]
        assert not re.search(r"(?<![A-Za-z_])print\(", code), f"runner.py:{i}: {line[:80]}"


def test_decide_receipt_action_log_to_unified():
    dbg = (SRC / "m7a_compat" / "dbg.py").read_text(encoding="utf-8")
    assert "决策[" in dbg and "回执 " in dbg
    runner = (SRC / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    assert "动作[input]" in runner
