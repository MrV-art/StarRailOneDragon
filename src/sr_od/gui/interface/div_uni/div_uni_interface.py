from qfluentwidgets import FluentIcon

from one_dragon_qt.widgets.pivot_navi_interface import PivotNavigatorInterface
from sr_od.context.sr_context import SrContext
from sr_od.gui.interface.div_uni.div_uni_run_interface import DivUniRunInterface
from sr_od.gui.interface.div_uni.div_uni_setting_interface import DivUniSettingInterface


class DivUniInterface(PivotNavigatorInterface):
    """差分宇宙（左侧导航）：运行 / 设置。"""

    def __init__(self, ctx: SrContext, parent=None):
        self.ctx: SrContext = ctx
        PivotNavigatorInterface.__init__(self, object_name='sr_div_uni_interface', parent=parent,
                                         nav_text_cn='差分宇宙', nav_icon=FluentIcon.GAME)

    def create_sub_interface(self):
        self.add_sub_interface(DivUniRunInterface(ctx=self.ctx))
        self.add_sub_interface(DivUniSettingInterface(ctx=self.ctx))
