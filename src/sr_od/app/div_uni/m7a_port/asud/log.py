# 把 ASU 的 log 调用转发到本项目的 m7a_compat.log。
#
# ASU 的约定：log.info/warning/error/debug、my_print（= print）、print_exc、set_debug。

from __future__ import annotations

import traceback

try:
    from ...m7a_compat.log import log as _log
except Exception:                            # noqa: BLE001
    import logging
    _log = logging.getLogger("asud")


log = _log
my_print = print
_debug = 0


def set_debug(value):
    global _debug
    _debug = int(bool(value))
    try:
        _log.setLevel(10 if _debug else 20)
    except Exception:                        # noqa: BLE001
        pass


def print_exc(msg=None):
    if msg:
        _log.warning("%s", msg)
    _log.debug("%s", traceback.format_exc())
