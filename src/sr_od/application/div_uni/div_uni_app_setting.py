"""差分宇宙 · 一条龙条目上的「设置」齿轮入口（2026-12-26 作者）。

作者要求：像绝区零一条龙那样，每个 app 在「一条龙运行」列表里能点齿轮打开自己的设置；
星铁之前所有 app 都没有 `*_app_setting.py` ⇒ `AppSettingManager.settable_app_ids` 为空 ⇒
`OneDragonRunInterface._update_setting_btn_visibility()` 把全部齿轮隐藏了。

框架按约定自动发现：同 app 目录（本文件所在 `sr_od/application/div_uni/`）下的
`*_app_setting.py` 里，唯一的 `AppSettingProvider` 子类。
- `app_id` 必须等于 `div_uni_const.APP_ID`
- `setting_type = SettingType.INTERFACE`：点齿轮 → `AppSettingManager._push_interface`
  → `interface_cls(ctx)` → `PivotNavigatorInterface.push_setting_interface(nav_text, instance)`，
  把「差分宇宙设置」整页推入「一条龙运行」的 PageStackWrapper（左上返回箭头自动出现）。
- 设置界面复用 `DivUniSettingInterface`（每周积分目标 18000 / 跳过进场）。
"""
from one_dragon_qt.services.app_setting.app_setting_provider import (
    AppSettingProvider,
    SettingType,
)


class DivUniAppSettingProvider(AppSettingProvider):
    """差分宇宙的 app 设置提供者（一条龙运行列表里那一行的齿轮）。"""

    app_id = "div_uni"
    setting_type = SettingType.INTERFACE

    @staticmethod
    def get_setting_cls() -> type:
        from sr_od.gui.interface.div_uni.div_uni_setting_interface import (
            DivUniSettingInterface,
        )

        return DivUniSettingInterface
