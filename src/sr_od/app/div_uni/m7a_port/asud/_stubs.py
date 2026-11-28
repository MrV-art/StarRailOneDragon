# diver.py 只用两处第三方库，本机没装，这里给最小桩（都只在它的 CLI main() 里用到）：
#   keyboard.on_press(...)  —— 全局热键回调；我们不用它的 CLI，置空
#   pytz.timezone(...)      —— 时区表；用固定偏移替代

from __future__ import annotations

from datetime import timedelta, timezone


def on_press(callback=None):          # noqa: D103 - keyboard.on_press 的桩
    return None


def _fixed(hours):
    return timezone(timedelta(hours=hours))


class _Tz:
    @staticmethod
    def timezone(name):
        return {
            "America": _fixed(-6),
            "Asia": _fixed(8),
            "Europe": _fixed(0),
        }.get(str(name).split("/")[0], _fixed(8))


timezone_module = _Tz()
