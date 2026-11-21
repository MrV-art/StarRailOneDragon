"""``cfg`` 对象：给移植过来的差分宇宙模块提供配置面。

这里只实现 **vendor 代码真正用到的成员**（11 个属性 + 3 个方法），
默认值取自 M7A ``config.yaml``，语义保持一致：

===========================  =========================================  ==========
成员                          语义                                       默认值
===========================  =========================================  ==========
``weekly_divergent_type``    积分奖励用的模式 normal / cycle            ``"cycle"``
``weekly_divergent_level``   难度 1-6（6 = 常规演算星阶）               ``5``
``weekly_divergent_stable_mode`` 低性能兼容模式（提高交互成功率）         ``False``
``weekly_divergent_bonus_enable`` 领奖后是否饰品提取                      ``False``
``weekly_divergent_timestamp``   上次领到积分奖励的时间戳                 ``0``
``divergent_station_priority_enable`` 是否启用自定义站点优先级            ``False``
``divergent_station_priority``   站点优先级 dict（名称 -> 数值越小越优先） 见下
``divergent_station_disabled``   禁用站点列表（有重抽次数时避开）          ``[]``
``refresh_hour``             每日/每周刷新小时                           ``4``
``game_title_name``          游戏窗口标题                               ``"崩坏：星穹铁道"``
``notify_template``          通知文案模板 dict                          M7A 同名键
===========================  =========================================  ==========

方法：``get_value(key, default=None)`` / ``set_value(key, value)`` /
``save_timestamp(key)``。

持久化
------
**默认纯内存、不写任何文件**（本适配层的约定是「只新建文件、不碰仓库其它文件」）。
如果确实需要跨进程保留时间戳，设置环境变量 ``SR_OD_M7A_CFG=<json 路径>``，
本模块会在 ``set_value`` / ``save_timestamp`` 后原子写回该文件。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .log import log

#: M7A ``config.yaml`` 里 divergent_station_priority 的默认值
DEFAULT_STATION_PRIORITY = {
    "战斗": 1,
    "精英": 1,
    "事件": 2,
    "奖励": 2,
    "异常": 2,
    "铸造": 2,
    "空白": 3,
    "商店": 3,
    "财富": 3,
}

#: M7A ``config.yaml`` 里 notify_template 的默认值（只列差分宇宙用到的 + 常用几条）
DEFAULT_NOTIFY_TEMPLATE = {
    "Title": "三月七小助手|･ω･)",
    "SimulatedUniverseCompleted": "模拟宇宙已完成",
    "SimulatedUniverseRewardClaimed": "模拟宇宙奖励已领取",
    "SimulatedUniverseNotCompleted": "模拟宇宙未完成",
}

DEFAULTS = {
    # —— 差分宇宙积分奖励 ——
    "weekly_divergent_enable": False,
    "weekly_divergent_type": "cycle",
    "weekly_divergent_level": 5,
    "weekly_divergent_stable_mode": False,
    "weekly_divergent_bonus_enable": False,
    "weekly_divergent_timestamp": 0,
    # —— 站点优先级 ——
    "divergent_station_priority_enable": False,
    "divergent_station_priority": dict(DEFAULT_STATION_PRIORITY),
    "divergent_station_disabled": [],
    # —— 存档 / 每日计数 ——
    "divergent_auto_save_enable": True,
    "divergent_universe_daily_completed_count": 0,
    "divergent_universe_daily_completed_timestamp": 0,
    "divergent_universe_weekly_completed_count": 0,
    "divergent_universe_weekly_completed_timestamp": 0,
    # —— 通用 ——
    "refresh_hour": 4,
    "game_title_name": "崩坏：星穹铁道",
    "notify_template": dict(DEFAULT_NOTIFY_TEMPLATE),
    # —— 移植模块通过 get_value 读到的几个键（M7A 同名默认值）——
    "hotkey_auto_battle": "v",
    "auto_battle_detect_enable": True,
    "game_optimization_enable": True,
    "universe_timestamp": 0,
}

#: 配置文件（可选）。默认不设置 -> 纯内存。
_CFG_ENV = "SR_OD_M7A_CFG"


class Config:
    """支持 ``cfg.xxx`` 属性访问 + ``get_value`` / ``set_value`` 的配置容器。"""

    def __init__(self, values: dict | None = None):
        object.__setattr__(self, "_values", dict(DEFAULTS))
        if values:
            self._values.update(values)
        path = os.environ.get(_CFG_ENV)
        object.__setattr__(self, "_path", Path(path) if path else None)
        if self._path is not None and self._path.exists():
            self._load()

    # -- 属性访问 -----------------------------------------------------
    def __getattr__(self, name: str):
        values = object.__getattribute__(self, "_values")
        if name in values:
            return values[name]
        raise AttributeError(f"M7A 兼容层 cfg 没有配置项 {name!r}")

    def __setattr__(self, name: str, value) -> None:
        if name.startswith("_"):
            object.__setattr__(self, name, value)
            return
        self._values[name] = value

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(self._values))

    # -- 方法（M7A 同名） ---------------------------------------------
    def get_value(self, key: str, default=None):
        return self._values.get(key, default)

    def set_value(self, key: str, value) -> None:
        self._values[key] = value
        self._persist()

    def save_timestamp(self, key: str) -> float:
        """把当前时间写进 ``key``（M7A：``cfg.save_timestamp("weekly_divergent_timestamp")``）。"""
        now = time.time()
        self._values[key] = now
        self._persist()
        log.debug("cfg.save_timestamp(%s) = %.3f", key, now)
        return now

    def get_timestamp(self, key: str) -> float:
        """读时间戳；缺失/非法一律返回 0.0，方便 ``Date.is_next_*`` 直接吃。"""
        try:
            return float(self._values.get(key, 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def as_dict(self) -> dict:
        return dict(self._values)

    def update(self, mapping: dict) -> None:
        self._values.update(mapping)
        self._persist()

    # -- 可选持久化 ---------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._values.update(data)
                log.info("已从 %s 载入 M7A 兼容层配置", self._path)
        except Exception as exc:
            log.warning("读取 %s 失败，使用默认值：%s", self._path, exc)

    def _persist(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps(self._values, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            os.replace(tmp, self._path)
        except Exception as exc:
            log.warning("写入 %s 失败：%s", self._path, exc)


#: 模块级单例：移植代码是 ``from ... import cfg`` 然后 ``cfg.weekly_divergent_level``
cfg = Config()


def get_control_backend(config=None) -> str:
    """M7A 的 ``get_control_backend(cfg)``：返回控制后端。

    我们只做本地窗口驱动（local），没有 cloud / adb 后端，
    因此恒返回 ``"local"``。移植代码里 ``== "cloud"`` 的分支会自然走不到。
    """
    return "local"


__all__ = ["Config", "cfg", "get_control_backend", "DEFAULTS",
           "DEFAULT_STATION_PRIORITY", "DEFAULT_NOTIFY_TEMPLATE"]
