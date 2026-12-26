from qfluentwidgets import FluentIcon
from typing import List

from one_dragon_qt.widgets.pivot_navi_interface import PivotNavigatorInterface
from one_dragon_qt.widgets.setting_card.app_run_card import AppRunCard
from sr_od.context.sr_context import SrContext
from sr_od.gui.interface.one_dragon.sr_echo_of_war_setting_interface import EchoOfWarSettingInterface
from sr_od.gui.interface.one_dragon.sr_od_setting_interface import SrOdSettingInterface
from sr_od.gui.interface.one_dragon.sr_one_dragon_run_interface import SrOneDragonRunInterface
from sr_od.gui.interface.one_dragon.sr_power_plan_interface import PowerPlanInterface


class SrOneDragonInterface(PivotNavigatorInterface):

    def __init__(self, ctx: SrContext, parent=None):
        self.ctx: SrContext = ctx
        PivotNavigatorInterface.__init__(
            self,
            nav_icon=FluentIcon.BUS,
            object_name='one_dragon_interface',
            parent=parent,
            nav_text_cn='一条龙'
        )

        self._app_run_cards: List[AppRunCard] = []

    def create_sub_interface(self):
        # ★ 2026-12-26（作者：像绝区零那样 app 行上有设置齿轮）：一条龙运行页必须包一层 PageStackWrapper，
        #   齿轮的 INTERFACE 型设置才会被 push_setting_interface 推入（不包的话 currentWidget 不是
        #   PageStackWrapper ⇒ push 静默什么也不做）。app 设置提供者见各 app 目录的 *_app_setting.py
        #   （目前：div_uni → 差分宇宙设置）。
        self.add_sub_interface(SrOneDragonRunInterface(self.ctx), enable_page_stack=True)
        self.add_sub_interface(PowerPlanInterface(self.ctx))
        self.add_sub_interface(EchoOfWarSettingInterface(self.ctx))
        self.add_sub_interface(SrOdSettingInterface(self.ctx))
