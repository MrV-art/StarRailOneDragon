from typing import Optional

from one_dragon.base.operation.application_base import Application
from one_dragon_qt.view.app_run_interface import AppRunInterface
from sr_od.application.div_uni import div_uni_const
from sr_od.application.div_uni.div_uni_app import DivUniApp
from sr_od.context.sr_context import SrContext


class DivUniRunInterface(AppRunInterface):
    """差分宇宙·运行（一条龙用的 app 入口：开始/停止 + 运行日志）。"""

    def __init__(self,
                 ctx: SrContext,
                 parent=None):
        self.ctx: SrContext = ctx
        AppRunInterface.__init__(
            self,
            ctx=ctx,
            app_id=div_uni_const.APP_ID,
            object_name='sr_div_uni_run_interface',
            nav_text_cn='运行',
            parent=parent,
        )

    def get_app(self) -> Application:
        return DivUniApp(self.ctx)
