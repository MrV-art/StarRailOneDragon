"""差分宇宙 应用实现（2026-11-08 新增）

设计取舍（为什么是"子线程 + 轮询"而不是一堆 operation node）：

    差分宇宙的一局是**连续十几分钟**的手感流程：进场 → 清区域 → 事件对话 → 战斗 →
    选站点卡 → 过门 → …… → 13/13 结算。每一步都强依赖上一步的画面，天然是"一条剧本"，
    而不是"每帧判一次状态再决策"。这套剧本已经写在 `sr_od/app/div_uni/div_uni_auto.py`
    里（含 OCR 判界面、SendInput 转向、门模板 + 时间一致性、奇迹/站点卡策略等，实测通关过）。

    所以这里**不重写流程**，只把它挂进应用框架：
      · 起一个 daemon 线程跑**新外层循环** `runner._our_loop()`（G6-2，2026-12-16 起；旧 `div_uni_auto.run()` 已退役）；
      · operation node 每 2 秒回来看一眼线程活没活，上报「运行中」；
      · 线程结束后按返回值判 round_success / round_fail。

    好处：框架的界面、停止按钮、通知、运行记录都还能正常工作，
    不会被一个十几分钟的阻塞调用卡死。

⚠️ 新循环通过 `m7a_compat.one_dragon_bridge` 挂到 `ctx.controller`（帧/输入的唯一桥）；
   G6-1 之后 `m7a_port` 不再 import div_uni_auto。
"""

import threading
from typing import Optional

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni import div_uni_const
from sr_od.application.div_uni.div_uni_config import DivUniConfig
from sr_od.application.sr_application import SrApplication
from sr_od.context.sr_context import SrContext

# 一局的硬上限（秒）。13 个区域实测 30~60 分钟，给 90 分钟兜底，防止线程永久挂着。
FLOW_TIMEOUT_SECONDS = 90 * 60


class DivUniApp(SrApplication):

    def __init__(self, ctx: SrContext, config: Optional[DivUniConfig] = None):
        self.config = config if config is not None else DivUniConfig()
        SrApplication.__init__(
            self,
            ctx,
            div_uni_const.APP_ID,
            op_name=gt(div_uni_const.APP_NAME),
            need_check_game_win=True,
        )
        self._thread: Optional[threading.Thread] = None
        self._result: Optional[int] = None      # 0 = 成功，其它 = 失败
        self._error: Optional[str] = None
        self._started_at: float = 0.0
        self._last_report: int = 0              # 上次上报的整分钟数

    # ---------------- operation node ----------------

    @operation_node(name='差分宇宙', is_start_node=True)
    def run_flow(self) -> OperationRoundResult:
        if self._thread is None:
            self._start_worker()
            return self.round_wait('已启动差分宇宙流程', wait=2)

        if self._thread.is_alive():
            self._report_progress()
            if self._elapsed() > FLOW_TIMEOUT_SECONDS:
                log.warning('差分宇宙流程超过 %d 秒仍未结束，判失败' % FLOW_TIMEOUT_SECONDS)
                return self.round_fail('流程超时')
            return self.round_wait('差分宇宙运行中', wait=2)

        if self._error:
            return self.round_fail(self._error)
        if self._result == 0:
            return self.round_success()
        return self.round_fail('流程未成功（返回 %s）' % self._result)

    # ---------------- 内部 ----------------

    def _start_worker(self) -> None:
        import time as _time
        self._started_at = _time.time()
        self._thread = threading.Thread(
            target=self._worker,
            name='div_uni_flow',
            daemon=True,
        )
        self._thread.start()
        log.info('差分宇宙：已启动后台流程线程（max_areas=%d, skip_entry=%s）'
                 % (self.config.max_areas, self.config.skip_entry))

    def _worker(self) -> None:
        """★ G6-2（2026-12-16）：一条龙入口改走**新外层循环** `runner._our_loop`。

        以前这里调旧 `div_uni_auto.run()`（7000 行旧模块的外层循环，只有"区域段"委托了新单步）。
        现在与单步 / 连续跑**同一个决策链**（㉑ 闸门保证）：
          bridge.install_bridge(ctx.controller) → entry.install_entry_hook()
          → runner.ensure_ready(enter_run=not skip_entry) → runner._our_loop(du)
        """
        import types

        from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
        from sr_od.app.div_uni.m7a_port import entry, runner
        from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

        ctl = getattr(self.ctx, "controller", None)
        if ctl is None:
            self._error = "ctx.controller 不可用"
            self._result = -1
            return
        installed = False
        try:
            bridge.install_bridge(ctl)
            installed = True
            entry.install_entry_hook()
            if not runner.ensure_ready(ctl, enter_run=not self.config.skip_entry):
                log.warning('差分宇宙：ensure_ready 失败（没进到局内）')
                self._result = 3
                return
            du = DivergentUniverse()
            du.process_re_enter = types.MethodType(runner._our_re_enter, du)
            du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
            du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
            ok = runner._our_loop(du, max_minutes=FLOW_TIMEOUT_SECONDS / 60.0)
            if ok is None:
                log.error('差分宇宙：主循环返回 None（不是 True/False）——见 docs/FMEA-主循环裸return.md')
            self._result = 0 if ok else 1
        except Exception as e:                      # noqa: BLE001 保底，别让线程静默死掉
            import traceback
            self._error = '%s: %s' % (type(e).__name__, e)
            log.error('差分宇宙流程异常：%s' % self._error)
            log.error(traceback.format_exc())
            self._result = -1
        finally:
            # ★ G6-2：收尾必须释放按键 + 卸载桥（桥是进程级全局，不卸会污染下一个 app）
            try:
                if installed:
                    b = bridge.current_input()
                    if b is not None:
                        b.release_all_keys('div_uni_app 收尾')
                    bridge.uninstall_bridge()
            except Exception as _e:                 # noqa: BLE001
                log.debug('差分宇宙收尾忽略异常：%s' % _e)

    def _elapsed(self) -> float:
        import time as _time
        return _time.time() - self._started_at if self._started_at else 0.0

    def _report_progress(self) -> None:
        """每分钟写一条日志，方便看它到底跑到哪儿了（流程自己也会打详细日志）。"""
        minute = int(self._elapsed() // 60)
        if minute > self._last_report:
            self._last_report = minute
            log.info('差分宇宙：已运行 %d 分钟，仍在处理中…' % minute)


def __debug():
    ctx = SrContext()
    ctx.init_ocr()
    ctx.init_by_config()
    ctx.init_for_sim_uni()
    ctx.start_running()
    app = DivUniApp(ctx)
    app.execute()
    ctx.stop_running()


if __name__ == '__main__':
    __debug()
