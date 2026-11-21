"""杂项兼容面：``Date`` / ``NotificationLevel`` / ``game_option_enabled`` /
``Base`` / ``Power`` / ``wait_for_weekly_reward``。

移植代码里出现的**全部**杂项名字就是上面这 6 个（已用 grep 核对过），
所以这里只做这些，多一个都不加。

真假对照见 README：
* ``Date`` / ``NotificationLevel`` / ``game_option_enabled`` —— 真实现（逻辑照抄 M7A）；
* ``Base.send_notification_with_screenshot`` —— **假实现**（只写日志，不推送）；
* ``Power`` / ``wait_for_weekly_reward`` —— 明确抛 ``NotImplementedError`` 的桩
  （不在差分宇宙主链路上，见 README「已知缺口」）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .log import log


# ---------------------------------------------------------------------------
# Date（照抄 M7A utils/date.py 的两个判定，语义保持完全一致）
# ---------------------------------------------------------------------------
class Date:
    """游戏刷新周期的判定工具。

    注意：这两个函数判断的是「时间戳 ts 所属的**已过去**的刷新周期
    是否已经结束」，也就是「这份记录是不是过期了」。
    """

    @staticmethod
    def is_next_x_am(timestamp, hour: int = 4) -> bool:
        """以每日 ``hour`` 点为界，判断 ``timestamp`` 是否已经过了下一次刷新。"""
        dt_object = datetime.fromtimestamp(timestamp)
        current_time = datetime.now()

        if dt_object.hour < hour:
            next_x_am = dt_object.replace(hour=hour, minute=0, second=0, microsecond=0)
        else:
            next_x_am = dt_object.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=1)

        return current_time >= next_x_am

    @staticmethod
    def is_next_mon_x_am(timestamp, hour: int = 4) -> bool:
        """以「周一 hour 点」为界，判断 ``timestamp`` 是否已经过了下一次周刷新。"""
        dt_object = datetime.fromtimestamp(timestamp)
        current_time = datetime.now()

        if dt_object.weekday() == 0 and dt_object.hour < hour:
            next_monday_x_am = dt_object.replace(hour=hour, minute=0, second=0, microsecond=0)
        else:
            days_until_next_monday = (7 - dt_object.weekday()) % 7 if dt_object.weekday() != 0 else 7
            next_monday_x_am = (dt_object.replace(hour=hour, minute=0, second=0, microsecond=0)
                                + timedelta(days=days_until_next_monday))

        return current_time >= next_monday_x_am


# ---------------------------------------------------------------------------
# NotificationLevel（M7A module/notification/notification.py）
# ---------------------------------------------------------------------------
class NotificationLevel:
    """通知级别常量（与 M7A 同值）。"""

    ALL = "all"        # 所有通知
    ERROR = "error"    # 仅错误和异常通知

    DISPLAY = {
        ALL: "全部",
        ERROR: "仅错误",
    }


# ---------------------------------------------------------------------------
# 游戏优化总开关
# ---------------------------------------------------------------------------
def game_option_enabled(config, name: str) -> bool:
    """M7A 语义：``game_optimization_enable`` 总开关 + 子开关。

    本适配层要求**恒返回 False**：我们不走 M7A 的画质/自动战斗优化分支，
    那些键在我们工程里没有对应配置，返回 True 会让它去点一堆不该点的东西。
    """
    return False


# ---------------------------------------------------------------------------
# Base（移植代码只调用它的静态方法）
# ---------------------------------------------------------------------------
class Base:
    """M7A ``tasks/base/base.py`` 的最小替身。

    ``send_notification_with_screenshot`` 的**真实行为是只写日志**：
    我们工程有自己的通知通道，这里不假装推送成功，也不阻塞主流程。
    如需接入，给 ``Base.notifier`` 赋一个可调用对象
    ``notifier(message, level, screenshot)`` 即可。
    """

    notifier = None

    @staticmethod
    def send_notification_with_screenshot(message, level=NotificationLevel.ERROR, screenshot=None):
        for part in str(message).split("\n"):
            if part.strip():
                log.info(part.strip())

        if Base.notifier is not None:
            try:
                Base.notifier(message, level, screenshot)
            except Exception as exc:
                log.warning("M7A 兼容层通知回调失败：%s", exc)
        else:
            log.debug("Base.send_notification_with_screenshot: 未配置通知回调，仅记录日志（level=%s）", level)


# ---------------------------------------------------------------------------
# 主链路之外的桩（缺它们移植文件连 import 都过不去）
# ---------------------------------------------------------------------------
class Power:
    """M7A 的体力模块。差分宇宙只在「领奖后饰品提取」分支用到，未移植。"""

    @staticmethod
    def process_immersifier_only(*args, **kwargs):
        raise NotImplementedError(
            "Power.process_immersifier_only 未移植：饰品提取属于体力模块，"
            "不在差分宇宙主链路上（weekly_divergent_bonus_enable 保持 False 即可绕开）"
        )


def wait_for_weekly_reward(*args, **kwargs):
    """M7A ``tasks/weekly/weekly_reward.py::wait_for_weekly_reward``。

    它会去点「一键领取 / 清理助燃券 / 关闭弹窗」，依赖 M7A 自己的界面状态机，
    我们没移植，所以明确抛错而不是返回 False/True 假装成功。
    """
    raise NotImplementedError(
        "wait_for_weekly_reward 未移植：周期奖励弹窗流程依赖 M7A 的 screens.json 状态机；"
        "请由我们自己的领奖流程负责"
    )


__all__ = [
    "Date",
    "NotificationLevel",
    "game_option_enabled",
    "Base",
    "Power",
    "wait_for_weekly_reward",
]
