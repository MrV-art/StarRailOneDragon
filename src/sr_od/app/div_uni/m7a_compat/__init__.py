"""M7A（三月七助手）差分宇宙模块 · 适配层。

用途
----
让从 M7A 移植过来的 ``tasks/weekly/divergent_universe.py``（本仓库
``src/sr_od/app/div_uni/m7a_port/divergent_universe.py``，业务逻辑一行未改）
能在我们的工程里 import 并运行。

对外只暴露移植代码依赖的 7 个名字（**签名与语义都尽量对齐 M7A**）::

    from sr_od.app.div_uni.m7a_compat import auto, cfg, log, screen
    from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot
    from sr_od.app.div_uni.m7a_compat.misc import NotificationLevel, Date

哪些是真实现、哪些是桩，见同目录 ``README.md``。

注意：``log`` 导出的必须是 **Logger 实例**（M7A 就是这么用的），
不是 ``log`` 模块本身。子模块 ``log`` 仍然可以 ``from .log import log`` 取到同一个实例。
"""

from __future__ import annotations

# ``log`` 先导入：其它模块的日志都要用它
from .log import log                         # noqa: E402  (顺序有意义)
from . import paths                          # noqa: E402
from .config import cfg                      # noqa: E402
from . import screen                         # noqa: E402
from .screenshot import Screenshot           # noqa: E402
from .automation import auto                 # noqa: E402
from .misc import Date, NotificationLevel, game_option_enabled  # noqa: E402

__all__ = [
    "auto",
    "cfg",
    "log",
    "screen",
    "paths",
    "Screenshot",
    "Date",
    "NotificationLevel",
    "game_option_enabled",
]
