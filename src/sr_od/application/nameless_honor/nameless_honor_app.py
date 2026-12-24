import time

from cv2.typing import MatLike
from typing import ClassVar

from one_dragon.base.matcher.match_result import MatchResult
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils.i18_utils import gt
from sr_od.application.nameless_honor import nameless_honor_const
from sr_od.application.sr_application import SrApplication
from sr_od.context.sr_context import SrContext
from sr_od.operations.back_to_normal_world_plus import BackToNormalWorldPlus
from sr_od.operations.menu import phone_menu_utils, phone_menu_const
from sr_od.operations.menu.open_phone_menu import OpenPhoneMenu
from sr_od.screen_state import common_screen_state


def _honor_page_ready(ctx: SrContext, screen: MatLike) -> bool:
    """无名勋礼页是否已经显示出来（2026-12-24 4.8 新赛季：点完「无名勋礼」后页面要 ~1~3 s 才出来）。

    任一满足即算页面到了：
      · tab1 / tab2 图标模板命中（无名勋礼 主页）
      · OCR 见「开启无名勋礼」（4.8 新赛季首次打开的全屏「开启无名勋礼」页）
      · 左上标题「无名勋礼」（二级页面标题）
    """
    if phone_menu_utils.get_nameless_honor_tab_pos(ctx, screen, 1, alert=False) is not None:
        return True
    if phone_menu_utils.get_nameless_honor_tab_pos(ctx, screen, 2, alert=False) is not None:
        return True
    if common_screen_state.in_secondary_ui(ctx, screen, '无名勋礼'):
        return True
    return screen_utils.find_area(ctx, screen, '菜单', '无名勋礼-开启无名勋礼') == FindAreaResultEnum.TRUE


class NamelessHonorApp(SrApplication):

    STATUS_WITH_ALERT: ClassVar[str] = '红点'
    STATUS_NO_ALERT: ClassVar[str] = '无红点'

    def __init__(self, ctx: SrContext):
        """
        1. 从菜单打开无名勋礼 如果有红点的话
        2. 到Tab-2领取点数 如果有红点的话
        3. 到Tab-1领取奖励 如果有的话
        4. 返回菜单
        """
        SrApplication.__init__(self, ctx, nameless_honor_const.APP_ID, op_name=gt('无名勋礼', 'game'),
                       run_record=ctx.nameless_honor_run_record)

    @operation_node(name='开始前返回', is_start_node=True)
    def back_at_first(self) -> OperationRoundResult:
        op = BackToNormalWorldPlus(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='开始前返回')
    @operation_node(name='打开菜单')
    def open_menu(self) -> OperationRoundResult:
        op = OpenPhoneMenu(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开菜单')
    @operation_node(name='点击无名勋礼')
    def _click_honor(self) -> OperationRoundResult:
        screen = self.last_screenshot
        result: MatchResult = phone_menu_utils.get_phone_menu_item_pos(self.ctx, screen, phone_menu_const.NAMELESS_HONOR, alert=True)
        if result is None:
            return self.round_success(NamelessHonorApp.STATUS_NO_ALERT)
        else:
            self.ctx.controller.click(result.center)
            return self.round_success(NamelessHonorApp.STATUS_WITH_ALERT, wait=1)

    @node_from(from_name='点击无名勋礼', status=STATUS_WITH_ALERT)
    @operation_node(name='等无名勋礼页', node_max_retry_times=8)
    def _wait_honor_page(self) -> OperationRoundResult:
        """点完「无名勋礼」后**等页面加载**（2026-12-24 4.8 新赛季事故 04:19 的修）。

        以前点完 0.46 s 就进「点击任务」查 tab（4 次重试只覆盖 ~1.5 s），页面要 ~2 s 才出来
        ⇒ 判「无红点」跳过 → 完成后返回 卡在「开启无名勋礼」全屏页（BackToNormalWorldPlus 点空 15 次）。
        现在：页面可见（tab / 「开启无名勋礼」 / 标题「无名勋礼」）才继续；否则 retry（0.8 s，最多 8 次）。
        """
        screen = self.last_screenshot
        if _honor_page_ready(self.ctx, screen):
            return self.round_success(wait=0.2)
        return self.round_retry('等无名勋礼页加载', wait=0.8)

    @node_from(from_name='等无名勋礼页')
    @operation_node(name='点击任务')
    def _click_tab_2(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 跳转第二页
        result: MatchResult = phone_menu_utils.get_nameless_honor_tab_pos(self.ctx, screen, 2, alert=True)
        # 没有第二页
        if result is None:
            # 是否是版本更新后第一次打开此页面
            # 4.8 新赛季首次打开：这一屏是「开启无名勋礼」全屏页 ⇒ 直接点它进 无名勋礼 主页
            #   （2026-12-24 实机：点完直接到 无名勋礼 主页，有 tab1/tab2 + 右上 X；旧代码点完还
            #    sleep(1)+click() 一下——4.8 下那下会落到奖励格子上，去掉，改成 round_wait 等页面）
            result_new_ver = self.round_by_find_and_click_area(screen, '菜单', '无名勋礼-开启无名勋礼')
            if result_new_ver.is_success:
                return self.round_wait('已点「开启无名勋礼」，等无名勋礼页', wait=1.5)
            # 啥都找不到
            return self.round_retry(NamelessHonorApp.STATUS_NO_ALERT, wait=0.8)
        else:
            self.ctx.controller.click(result.center)
            return self.round_success(NamelessHonorApp.STATUS_WITH_ALERT, wait=1)

    @node_from(from_name='点击任务')
    @operation_node(name='领取任务奖励')
    def _claim_task(self) -> OperationRoundResult:
        screen = self.last_screenshot
        result = self.round_by_find_and_click_area(screen, '菜单', '无名勋礼-任务-一键领取')

        if result.is_success:
            time.sleep(2)
            self.round_by_click_area('菜单', '无名勋礼-点击空白处关闭')  # 可能会出现一个升级的画面 多点击一次
            time.sleep(1)
            return self.round_success()
        else:
            return self.round_retry(wait=1)

    @node_from(from_name='点击任务', success=False)  # 任务没有红点时 返回奖励
    @node_from(from_name='领取任务奖励')  # 领取任务奖励后 返回奖励
    @node_from(from_name='领取任务奖励', success=False)  # 有新任务的时候这里会有红点 但不会有领取按钮 因此失败也继续
    @operation_node(name='点击奖励')
    def _click_tab_1(self) -> OperationRoundResult:
        screen = self.last_screenshot
        result: MatchResult = phone_menu_utils.get_nameless_honor_tab_pos(self.ctx, screen, 1, alert=True)
        if result is None:
            return self.round_success(NamelessHonorApp.STATUS_NO_ALERT)
        else:
            self.ctx.controller.click(result.center)
            return self.round_success(NamelessHonorApp.STATUS_WITH_ALERT, wait=1)

    @node_from(from_name='点击奖励')
    @operation_node(name='领取奖励')
    def _claim_reward(self) -> OperationRoundResult:
        screen = self.last_screenshot

        return self.round_by_find_and_click_area(screen, '菜单', '无名勋礼-奖励-一键领取',
                                                 success_wait=2, retry_wait=0.5)

    @node_from(from_name='领取奖励')
    @node_from(from_name='领取奖励', success=False)  # 没有奖励领取时也返回成功
    @operation_node(name='领取奖励后')
    def _check_screen_after_reward(self) -> OperationRoundResult:
        """
        可能出现选择奖励的框 通过判断左上角标题判断
        :return:
        """
        screen = self.last_screenshot
        if common_screen_state.in_secondary_ui(self.ctx, screen, '无名勋礼'):
            return self.round_success(wait=0.2)

        area_name_list = [
            '无名勋礼-奖励-取消',
            '无名勋礼-点击空白处关闭'
        ]
        for area_name in area_name_list:
            result = self.round_by_find_and_click_area(screen, '菜单', area_name)
            if result.is_success:
                return self.round_wait(result.status, wait=1)

        return self.round_retry('未知画面状态', wait=1)

    @node_from(from_name='点击无名勋礼', status=STATUS_NO_ALERT)  # 无名勋礼没有红点
    @node_from(from_name='点击奖励', status=STATUS_NO_ALERT)  # 奖励没有红点
    @node_from(from_name='领取奖励后')
    @node_notify(when=NotifyTiming.CURRENT_DONE)
    @operation_node(name='完成后返回')
    def back_at_last(self) -> OperationRoundResult:
        op = BackToNormalWorldPlus(self.ctx)
        return self.round_by_op_result(op.execute())


def __debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.start_running()
    op = NamelessHonorApp(ctx)
    op.execute()


if __name__ == '__main__':
    __debug()

