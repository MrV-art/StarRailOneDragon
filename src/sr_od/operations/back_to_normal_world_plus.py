import time
from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.sim_universe import sim_uni_screen_state
from sr_od.application.sim_universe.operations.bless.sim_uni_choose_bless import SimUniChooseBless
from sr_od.application.sim_universe.operations.bless.sim_uni_drop_bless import SimUniDropBless
from sr_od.application.sim_universe.operations.curio.sim_uni_choose_curio import SimUniChooseCurio, SimUniDropCurio
from sr_od.application.sim_universe.operations.sim_uni_event import SimUniEvent
from sr_od.application.sim_universe.operations.sim_uni_exit import SimUniExit
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import common_screen_state


#: ★ 2026-12-15：`_du_detect_state()` 返回这些状态 ⇒ 交给我们自己的状态机（ui_flow EXIT/STEPS 表）。
#:   `du_home` 单独走大厅退出；`world`/`unknown` 不接（保持原有其它逻辑）。
_DU_FLOW_STATES = frozenset({
    'in_run', 'pause', 'adventure_exit', 'settle_report', 'choice', 'station',
    'enemy_info', 'popup_close', 'du_mode_select', 'du_confirm', 'du_tab',
    'fenxiang', 'guide', 'menu',
})


class BackToNormalWorldPlus(SrOperation):

    # ★ 2026-11-09（作者要求）：兜底「点右上角返回」最多**连续**点这么多次。
    #   以前是**无限点** ✗ —— round_wait 返回 WAIT，operation.py 对 WAIT 直接 continue、
    #   还会把 node_retry_times 归零（见 operation.py:453-464），所以 node_max_retry_times=20
    #   根本兜不住；只要画面认不出来，它就会每 2.4 秒点一次「右上角返回」永不退出 ✗。
    #   2026-11-09 04:05 星铁接到昨晚遗留的游戏进程，就这样刷了 711 秒、整轮拖死 ✗。
    FALLBACK_CLICK_LIMIT = 15

    def __init__(self, ctx: SrContext):
        """
        返回普通大世界 增强版
        需要在任何情况下使用都能顺利地返回手机菜单 用于应用结束后 确保不会卡死下一个应用
        已考虑场景如下
        :param ctx:
        """
        SrOperation.__init__(self, ctx, op_name=gt('返回普通大世界'))
        self._fallback_clicks = 0        # 连续走「点右上角返回」兜底的次数
        self._last_was_fallback = False  # 上一轮是不是走了兜底（用来判断"连续"）

    @operation_node(name='画面识别', node_max_retry_times=20, is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot

        # 上一轮不是兜底 → 说明画面被认出来了，连续计数清零 ✓
        if not self._last_was_fallback:
            self._fallback_clicks = 0
        self._last_was_fallback = False

        # ★ 2026-12-15（作者）：**先认「我们状态机的起始节点」** ——
        #   `_du_detect_state()` 认出的差分宇宙状态（in_run / pause / adventure_exit /
        #   选择页 / 站点页 / 结算报告 / 大厅 / 菜单 / 指南 …）**全部交给状态机**：
        #   `div_uni_in_run()` / `div_uni_lobby()` → `entry.leave_to_world_via_zzz()`
        #   → `ui_flow.leave_to_world()`（EXIT 表，唯一实现，按流程走到 world）。
        #   旧代码把这支排在「模拟宇宙·大世界返回按钮」之后 ⇒ 差分宇宙局内永远先被
        #   判成「模拟宇宙关卡」⇒ SimUniExit 打开菜单↔点击结算 死循环
        #   （2026-12-15 04:06 / 06:12 各卡 1800s）。
        _du_state = self._du_detect_state()
        if _du_state in _DU_FLOW_STATES:
            return self.div_uni_in_run()
        if _du_state == 'du_home':
            return self.div_uni_lobby()


        # 先看看左上角是否退出按钮
        result = self.round_by_find_area(screen, '模拟宇宙', '大世界返回按钮')
        if result.is_success:
            # 判断是否在模拟宇宙内
            sim_uni_level_type = sim_uni_screen_state.get_level_type(self.ctx, screen)
            if sim_uni_level_type is not None:
                return self.sim_uni_exit()

            # 如果有返回按钮 又不是在模拟宇宙 则就是在逐光捡金内
            result = self.round_by_find_and_click_area(screen, '模拟宇宙', '大世界返回按钮')
            if result.is_success:
                return self.round_wait(wait=1)

            # 都不在的话 暂时不支持返回大世界
            return self.round_fail('未支持的副本画面')

        # 在可以移动的画面 - 普通大世界
        result = self.round_by_find_area(screen, '大世界', '角色图标')
        if result.is_success:  # 右上角有角色图标
            # 检测弹窗 "点击空白处关闭" 弹窗不会遮挡角色图标 需要先关闭
            result = self.round_by_find_and_click_area(screen, '大世界', '点击空白处关闭')
            if result.is_success:
                return self.round_wait(wait=1)
            return self.round_success()

        # 手机菜单
        result = self.round_by_find_area(screen, '菜单', '开拓等级')
        if result.is_success:
            self.round_by_click_area('菜单', '右上角返回')
            return self.round_wait(wait=1)

        # 模拟宇宙内的画面
        sim_uni_state = sim_uni_screen_state.get_sim_uni_screen_state(
            self.ctx, screen,
            event=True,
            bless=True,
            drop_bless=True,
            curio=True,
            drop_curio=True
        )
        if sim_uni_state is not None:
            # region 差分宇宙4.0
            if sim_uni_state == sim_uni_screen_state.ScreenState.SELECT_STATION.value:  # 选择站点卡
                self.ctx.controller.click(Point(160, 343))  # 第一个
                time.sleep(0.2)
                self.ctx.controller.click(Point(1626, 939))  # 确认
                return self.round_wait(sim_uni_state, wait=2)
            if sim_uni_state == sim_uni_screen_state.ScreenState.SELECT_NEXT_STATION.value:  # 选择下一站
                self.ctx.controller.click(Point(867, 589))  # 中间偏左
                time.sleep(0.1)
                self.ctx.controller.click(Point(701, 589))  # 第一个
                time.sleep(0.1)
                self.ctx.controller.click(Point(1152, 969))  # 确认
                return self.round_wait(sim_uni_state, wait=3)
            if sim_uni_state == sim_uni_screen_state.ScreenState.CHOOSE_WILL_POWER.value:  # 选择奇迹
                self.ctx.controller.click(Point(867, 589))  # 中间偏左
                time.sleep(0.1)
                self.ctx.controller.click(Point(475, 483))  # 第一个
                time.sleep(0.1)
                self.ctx.controller.click(Point(953, 969))  # 确认
                return self.round_wait(sim_uni_state, wait=1)
            if sim_uni_state == sim_uni_screen_state.ScreenState.AHA_MASK.value:  # 选择面具
                self.ctx.controller.click(Point(314, 914))  # 第一个
                time.sleep(1)
                self.ctx.controller.click(Point(1576, 982))  # 确认
                return self.round_wait(sim_uni_state, wait=1)
            # endregion

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_BLESS.value:
                return self.sim_uni_choose_bless()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_DROP_BLESS.value:
                return self.sim_uni_drop_bless()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_CURIOS.value:
                return self.sim_uni_choose_curio()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_DROP_CURIOS.value:
                return self.sim_uni_drop_curio()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_EVENT.value:
                return self.sim_uni_event()

        # 对话框 - 逐光捡金 退出确认
        result = self.round_by_find_and_click_area(screen, '逐光捡金', '退出对话框确认')
        if result.is_success:
            return self.round_wait(wait=5)

        # 列车补给 - 点击空白处继续
        if common_screen_state.is_express_supply(self.ctx, screen):
            common_screen_state.claim_express_supply(self.ctx)
            return self.round_wait(wait=2)

        # 战斗中 点击右上角后出现的画面 需要需要退出
        battle_exit_area_list = [
            ('模拟宇宙', '终止战斗并结算'),  # 模拟宇宙
        ]
        for area in battle_exit_area_list:
            result = self.round_by_find_and_click_area(screen, area[0], area[1])
            if result.is_success:
                return self.round_wait(result.status, wait=1)

        # 战斗结束后 出现的退出关卡
        result = self.round_by_find_and_click_area(screen, '战斗画面', '退出关卡按钮')
        if result.is_success:
            return self.round_wait(result.status, wait=2)

        # ★ 2026-12-24（作者）：4.8 新赛季的「无名勋礼·开启无名勋礼」全屏页 —— 没有右上角返回按钮；
        #   但页面上有个「开启无名勋礼」按钮：**直接点它**进 无名勋礼 主页（那页有右上 X 可退）。
        #   实机 2026-12-24 08:5x：点完直接到 无名勋礼 主页（有 tab1/tab2 + 右上 X）。
        result = self.round_by_find_and_click_area(screen, '菜单', '无名勋礼-开启无名勋礼')
        if result.is_success:
            return self.round_wait('无名勋礼开启页 ⇒ 点「开启无名勋礼」', wait=1.5)

        # 其他情况 - 均点击右上角触发返回上一级
        # ★ 2026-11-09 加限：认不出的画面不再无限点（见 FALLBACK_CLICK_LIMIT 注释）；
        #   超限时**存一张截图**（以前只有被杀掉之后的黑屏图，取不到卡住时的原文画面 ✗）
        self._fallback_clicks += 1
        self._last_was_fallback = True
        if self._fallback_clicks > self.FALLBACK_CLICK_LIMIT:
            try:
                file_name = self.save_screenshot(prefix='BackToNormalWorldPlus_stuck')
            except Exception:
                file_name = '（截图保存失败）'
            return self.round_fail(
                f'连续 {self._fallback_clicks - 1} 次点「右上角返回」都没离开当前画面'
                f'（截图 {file_name}）')
        # ★ 2026-11-13：星铁 4.7 的「无名勋礼·开启无名勋礼」全屏页**没有**右上角返回按钮 ✗，
        #   只吃 ESC → 兜底里每 3 次插一次 ESC（否则只会傻点十几次右上角、把后面的「每日实训」也拖死 ✗）
        if self._fallback_clicks % 3 == 0:
            # ★ 2026-12-24：键名 'escape' 不是 pynput 认识的名字（只认 Key 成员名 'esc'）⇒
            #   `get_keyboard_button('escape')` 返回裸字符串 ⇒ `Controller._resolve` 抛 `ValueError`
            #   ⇒ 被 `except Exception: pass` 吞掉 ⇒ **ESC 从没真的发出去**（11-13 加的兜底空转至今）。
            #   改用 `SrPcController.esc()`（= `btn_tap(game_config.key_esc)`，默认 'esc'，支持用户改键）。
            try:
                self.ctx.controller.esc()
            except Exception as exc:                 # noqa: BLE001
                log.warning('返回普通大世界：按 ESC 失败：%s', exc)
            return self.round_wait('按 ESC 尝试退出当前页面', wait=1)
        result = self.round_by_click_area('菜单', '右上角返回')
        return self.round_wait(result.status, wait=1)

    # ------------------------------------------------------------------
    # 差分宇宙（3.4）：局内 / 大厅 → 暂离回主世界
    # 表的唯一实现在 ``sr_od/app/div_uni/m7a_port/ui_flow.py``（EXIT 表）：
    #   in_run → ESC → pause → 点「暂离」 → world   （保留进度，绝不「结束并结算」）
    #   du_home → ESC → world
    # ------------------------------------------------------------------
    def _du_detect_state(self) -> str:
        """认当前是不是差分宇宙（认不出/异常一律当 unknown，不影响原有流程）。"""
        try:
            from sr_od.app.div_uni.m7a_port import ui_flow as du_flow

            return du_flow.detect_state()
        except Exception:                                # noqa: BLE001
            return 'unknown'

    @operation_node(name='差分宇宙局内暂离')
    def div_uni_in_run(self) -> OperationRoundResult:
        """局内：ESC → 暂离 → 主世界（进度保留）。"""
        try:
            from sr_od.app.div_uni.m7a_port import entry as du_entry

            ok, state = du_entry.leave_to_world_via_zzz()
        except Exception as exc:                         # noqa: BLE001
            return self.round_retry(f'差分宇宙暂离异常：{type(exc).__name__}', wait=1)
        if ok:
            return self.round_wait('差分宇宙已暂离 → 大世界', wait=1)
        return self.round_retry(f'差分宇宙暂离未完成：{state}', wait=1)

    @operation_node(name='差分宇宙大厅暂离')
    def div_uni_lobby(self) -> OperationRoundResult:
        """大厅（乐园漫记主页）：ESC → 主世界。"""
        try:
            from sr_od.app.div_uni.m7a_port import entry as du_entry

            ok, state = du_entry.leave_to_world_via_zzz()
        except Exception as exc:                         # noqa: BLE001
            return self.round_retry(f'差分宇宙大厅退出异常：{type(exc).__name__}', wait=1)
        if ok:
            return self.round_wait('差分宇宙大厅已退出 → 大世界', wait=1)
        return self.round_retry(f'差分宇宙大厅退出未完成：{state}', wait=1)

    def sim_uni_exit(self, is_in_x: bool = False) -> OperationRoundResult:
        op = SimUniExit(self.ctx, is_in_x, temporarily_leave=True)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_event(self) -> OperationRoundResult:
        op = SimUniEvent(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_choose_bless(self) -> OperationRoundResult:
        op = SimUniChooseBless(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_drop_bless(self) -> OperationRoundResult:
        op = SimUniDropBless(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_choose_curio(self) -> OperationRoundResult:
        op = SimUniChooseCurio(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_drop_curio(self) -> OperationRoundResult:
        op = SimUniDropCurio(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)


def __debug():
    ctx = SrContext()
    ctx.init_ocr()
    ctx.init_by_config()

    ctx.start_running()
    op = BackToNormalWorldPlus(ctx)
    op.execute()
    ctx.stop_running()


if __name__ == '__main__':
    __debug()
