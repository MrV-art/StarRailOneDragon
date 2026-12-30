"""极简 logger：对齐 M7A 的 ``log.xxx`` 用法。

M7A 里 ``log`` 是一个全局 Logger 实例（``utils/logger/logger.py``），
业务代码到处直接 ``log.info(f"...")``。移植过来的模块原样保留了这些调用，
所以这里必须提供**同名的实例**（不是模块），见 ``__init__.py`` 的导出。

特性
----
* 走标准库 ``logging``，不抢 root logger 的 handler；
* 可选写文件（设置环境变量 ``SR_OD_M7A_LOG_FILE`` 即可，默认不落盘）；
* 日志级别用 ``SR_OD_M7A_LOG_LEVEL``（DEBUG/INFO/WARNING/ERROR）覆盖，默认 INFO；
* ``hr()`` 复刻 M7A 的分节标题（业务代码里有 ``log.hr('准备差分宇宙', '0')``）。
"""

from __future__ import annotations

import logging
import os
import sys
import unicodedata
from pathlib import Path

_LOGGER_NAME = "sr_od.m7a_compat"

#: ★ 2026-12-31（作者：日志别东一块西一块 ⇒ 统一一个地方记录、都记下来）：
#:   差分宇宙的文本日志统一写 `<repo>/.log/div_uni.log`：
#:   m7a_compat 的 flow 每步结论/入口/门态、dbg.decide 决策、receipt 回执、
#:   动作存证摘要、OneDragon 应用日志（`attach_app_log()`）都进这一份。
#:   `SR_OD_M7A_LOG_FILE` / log_file 参数仍可覆盖。
_REPO_ROOT = Path(__file__).resolve().parents[5]


def default_log_file() -> str:
    """差分宇宙统一日志文件的默认路径（`.log/div_uni.log`）。"""
    return str(_REPO_ROOT / ".log" / "div_uni.log")


def attach_app_log() -> None:
    """把 OneDragon 应用日志（log.txt 那套）也写进统一日志文件（幂等）。"""
    try:
        od = logging.getLogger("OneDragon")
        if any(getattr(h, "_divuni_unified", False) for h in od.handlers):
            return
        h = logging.FileHandler(default_log_file(), encoding="utf-8")
        h.setFormatter(logging.Formatter(
            "%(asctime)s.%(msecs)03d [app %(filename)s %(lineno)d] [%(levelname)s] %(message)s",
            "%H:%M:%S"))
        h.setLevel(logging.INFO)
        h._divuni_unified = True          # type: ignore[attr-defined]
        od.addHandler(h)
    except Exception:                      # noqa: BLE001 - 日志文件不可用不能拖垮流程
        pass

_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
}


class Logger:
    """M7A 风格的极简 logger。"""

    def __init__(self, name: str = _LOGGER_NAME, level: str | int | None = None,
                 log_file: str | os.PathLike | None = None):
        self._logger = logging.getLogger(name)
        self._logger.setLevel(self._resolve_level(level))
        # 自己管理 handler，且不向 root 传播，避免把宿主的日志格式带乱。
        self._logger.propagate = False
        if not self._logger.handlers:
            self._logger.addHandler(self._make_stream_handler())

        self.log_file = log_file or os.environ.get("SR_OD_M7A_LOG_FILE") or default_log_file()
        self._file_handler = None
        if self.log_file:
            self._attach_file_handler(self.log_file)

    # -- 内部 ---------------------------------------------------------
    @staticmethod
    def _resolve_level(level) -> int:
        if isinstance(level, int):
            return level
        raw = level or os.environ.get("SR_OD_M7A_LOG_LEVEL") or "INFO"
        return _LEVELS.get(str(raw).upper(), logging.INFO)

    @staticmethod
    def _make_stream_handler() -> logging.Handler:
        handler = logging.StreamHandler(stream=sys.stderr)
        handler.setFormatter(logging.Formatter(
            "[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%H:%M:%S"
        ))
        return handler

    def _attach_file_handler(self, path) -> None:
        try:
            from pathlib import Path
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(target, encoding="utf-8")
            handler.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s"
            ))
            self._logger.addHandler(handler)
            self._file_handler = handler
        except Exception as exc:  # 写文件失败不能拖垮业务
            self._logger.warning("M7A 兼容层日志文件不可用：%s", exc)

    def set_level(self, level) -> None:
        self._logger.setLevel(self._resolve_level(level))

    # -- 对外（M7A 同名） ----------------------------------------------
    def debug(self, message, *args, **kwargs) -> None:
        self._logger.debug(message, *args, **kwargs)

    def info(self, message, *args, **kwargs) -> None:
        self._logger.info(message, *args, **kwargs)

    def warning(self, message, *args, **kwargs) -> None:
        self._logger.warning(message, *args, **kwargs)

    warn = warning

    def error(self, message, *args, **kwargs) -> None:
        self._logger.error(message, *args, **kwargs)

    def critical(self, message, *args, **kwargs) -> None:
        self._logger.critical(message, *args, **kwargs)

    def exception(self, message, *args, **kwargs) -> None:
        self._logger.exception(message, *args, **kwargs)

    # -- 分节标题（M7A utils/logger/logger.py::hr） --------------------
    def hr(self, title, level=0, write: bool = True) -> None:
        """打印分节标题。

        level 0::

            +------------------+
            |     标题         |
            +------------------+

        level 1::

            ======= 标题 =======

        level 2::

            ------- 标题 -------
        """
        try:
            text = str(title)
            if str(level) == "1":
                line = f"======= {text} ======="
            elif str(level) == "2":
                line = f"------- {text} -------"
            else:
                width = 115
                title_width = self._display_width(text)
                left = max(0, (width - title_width) // 2)
                right = max(0, width - title_width - left)
                line = "+" + "-" * width + "+\n" \
                       + "|" + " " * left + text + " " * right + "|" + "\n" \
                       + "+" + "-" * width + "+"
            if write:
                self.info(line)
        except Exception:  # 标题打印失败绝不影响业务
            self.debug("hr 输出失败：%s", title)

    @staticmethod
    def _display_width(text: str) -> int:
        """按终端显示宽度计算（CJK 算 2 列），否则中文标题会偏左。"""
        width = 0
        for char in text:
            width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        return width


#: 模块级实例：``from sr_od.app.div_uni.m7a_compat import log`` 拿到的是它
log = Logger()

__all__ = ["Logger", "log"]
