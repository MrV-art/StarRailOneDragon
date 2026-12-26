from PySide6.QtWidgets import QWidget
from qfluentwidgets import FluentIcon, SettingCardGroup

from one_dragon_qt.widgets.column import Column
from one_dragon_qt.widgets.setting_card.switch_setting_card import SwitchSettingCard
from one_dragon_qt.widgets.setting_card.text_setting_card import TextSettingCard
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext


class DivUniSettingInterface(VerticalScrollInterface):
    """差分宇宙设置（一条龙条目齿轮打开；作者 2026-12-26）：每周积分目标（默认 18000）+ 跳过进场（调试）。"""

    def __init__(self, ctx: SrContext, parent=None):
        self.ctx: SrContext = ctx

        VerticalScrollInterface.__init__(
            self,
            object_name='sr_div_uni_setting_interface',
            content_widget=None, parent=parent,
            nav_text_cn='差分宇宙设置'
        )

    def get_content_widget(self) -> QWidget:
        content_widget = Column()

        # 推入的二级页不显示 push 标题（PageStackWrapper.push_setting 的 title 没用上）⇒ 页内自己给个组标题
        group = SettingCardGroup(gt('差分宇宙设置'))

        self.weekly_score_target_opt = TextSettingCard(
            icon=FluentIcon.CALENDAR,
            title='每周积分目标',
            content='每周打到这个积分就停（游戏内上限 18000；0 = 不检查，照旧每次都跑）',
            input_placeholder='18000',
        )
        group.addSettingCard(self.weekly_score_target_opt)

        self.skip_entry_opt = SwitchSettingCard(
            icon=FluentIcon.GAME,
            title='跳过进场（调试用）',
            content='True = 假定已在局内，不走入口链',
        )
        group.addSettingCard(self.skip_entry_opt)

        content_widget.add_widget(group)
        content_widget.add_stretch(1)
        return content_widget

    def on_interface_shown(self) -> None:
        VerticalScrollInterface.on_interface_shown(self)

        self.weekly_score_target_opt.init_with_adapter(
            self.ctx.div_uni_config.weekly_score_target_adapter
        )
        self.skip_entry_opt.init_with_adapter(
            self.ctx.div_uni_config.get_prop_adapter('skip_entry')
        )
