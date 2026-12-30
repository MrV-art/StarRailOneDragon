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

#: 「每周跑到目标积分」最多连开几局（防死循环；一局 ~15~30 分钟）
WEEKLY_MAX_GAMES = 6


def _weekly_reached(cur: int, total: int, target: int) -> bool:
    """本周积分是否已达目标（`weekly_score.read_weekly_score` 的读数）：
    target<=0 或读不到（total<=0）⇒ False（fail-open，照常进局跑）。"""
    return bool(target > 0 and total > 0 and cur >= target)


def _read_weekly_from_screen(runner):
    """读**当前屏幕**的本周积分（差分宇宙大厅左下角 `18000/18000`）→ (cur, total)；读不到 (0,0)。
    只读、不发输入；复用 `weekly_score.read_weekly_score`。"""
    try:
        from sr_od.app.div_uni.m7a_port import weekly_score as _ws

        rows = runner._ocr_frame_norm(runner._frame_grab())
        return _ws.read_weekly_score(rows)
    except Exception:                        # noqa: BLE001
        return 0, 0


def _goto_weekly_detail_screen(runner) -> bool:
    """走到「指南 → 旷宇纷争 → 差分宇宙」**详情页**（那里左下显示 `周期积分 cur/total`，能读）。

    ★ 2026-12-24（作者）：`ensure_ready(enter_run=False)` 停在的是「难度 V 详情页」不是这屏；
      另一条能读分的路就是这里——指南里点「差分宇宙」后的详情页。复用 entry 的既有导航原语
      （`_open_guide` / `_click_std(GUIDE_PLANET_STD)` / `ui_flow._click_text_phys('divergent')`），不另写实现。
    已在大厅（能读分）就直接返回；局内/选择页先退回大世界。返回值只表示「走完了导航」，
    读不读得到由调用方再读一次 `_read_weekly_from_screen`。
    """
    import time as _time

    from sr_od.app.div_uni.m7a_port import entry as _E
    from sr_od.app.div_uni.m7a_port import ui_flow as _UF

    try:
        kind = runner._screen_kind()
    except Exception:                        # noqa: BLE001
        kind = ""
    if kind == "du_home":
        return True
    if kind in ("in_run", "pause", "choice_page", "station_select", "popup_close",
                "mask", "event_panel", "reward_popup", "enemy_info"):
        try:
            _E.leave_to_world_via_zzz(timeout=60.0)
        except Exception:                    # noqa: BLE001
            pass
    try:
        if runner._screen_kind() != "guide":
            if not _E._open_guide():
                return False
            _time.sleep(1.5)
        _E._click_std(*_E.GUIDE_PLANET_STD)
        _time.sleep(1.5)
        _UF._click_text_phys("divergent", timeout=8.0)   # noqa: SLF001 — ui_flow 唯一实现（下半屏按钮）
        _time.sleep(1.5)
        return True
    except Exception:                        # noqa: BLE001
        return False


def _back_to_world(runner) -> None:
    """从大厅 / 指南→差分宇宙详情页回大世界（复用 ui_flow 退场表）。失败只记日志。"""
    from sr_od.app.div_uni.m7a_port import entry as _E

    try:
        _E.leave_to_world_via_zzz(timeout=60.0)
    except Exception as exc:                 # noqa: BLE001
        log.debug('差分宇宙：回大世界异常：%s', exc)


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
        try:
            # ★ 2026-12-31（作者：统一日志）：应用日志也写进 .log/div_uni.log
            from sr_od.app.div_uni.m7a_compat.log import attach_app_log

            attach_app_log()
        except Exception:                  # noqa: BLE001
            pass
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
            # ★ 2026-12-28：动作级存证钩子从 app 启动就挂上 ⇒ 进局前（入口链/读分/暂离）的动作也有帧
            runner._ensure_action_evidence_hook()
            du = DivergentUniverse()
            du.process_re_enter = types.MethodType(runner._our_re_enter, du)
            du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
            du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
            # ★ 2026-12-23（作者）：「每周跑到 18000 就行」—— weekly_score_target>0 时走每周积分门
            #   （先到差分宇宙大厅读本周积分：已达标 ⇒ 不打；没到 ⇒ 跑，结算回来再看要不要再来一局）
            _target = int(self.config.weekly_score_target or 0)
            if _target > 0 and not self.config.skip_entry:
                self._result = 0 if self._run_weekly(ctl, runner, du, _target) else 1
                return
            if not runner.ensure_ready(ctl, enter_run=not self.config.skip_entry):
                log.warning('差分宇宙：ensure_ready 失败（没进到局内）')
                self._result = 3
                return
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
            # ★ 2026-12-28：存证写盘在后台线程 → 收尾把队列写完再走（atexit 也会 flush，这里是双保险）
            try:
                from sr_od.app.div_uni.m7a_port import evidence as _ev
                _ev.flush(10.0)
            except Exception as _e:                 # noqa: BLE001
                log.debug('存证 flush 忽略异常：%s' % _e)

    def _run_weekly(self, ctl, runner, du, target: int) -> bool:
        """「每周跑到 target 就行」（作者 2026-12-23；2026-12-24 v2）。

        读分点有两个（都能读到 `周期积分 18000/18000`，实机验证）：
          · 差分宇宙大厅（`du_home`，左下角标志）
          · 指南 → 旷宇纷争 → 差分宇宙 **详情页**（左下「周期积分 18000/18000」，点它同样开「积分奖励」面板）
        一条龙从大世界起跑时：读不到 ⇒ 先走到详情页读（`_goto_weekly_detail_screen`）——
          ① 已达 target ⇒ **不进局**：满则领奖（`weekly_claim.claim_weekly_rewards()` 按屏自动选点击点）→
             `_back_to_world` 回大世界 → 成功返回；
          ② 没到 ⇒ 进局打一局（`ensure_ready(enter_run=True)` + `_our_loop`）→ 打完回大厅读分，再判；
          ③ 读不到（OCR 失败）⇒ fail-open：第一局前照老行为跑一局；跑过一局还读不到就不再开新局。
        上限：`WEEKLY_MAX_GAMES` 局 / `FLOW_TIMEOUT_SECONDS` 总时长。
        """
        import time as _time

        from sr_od.app.div_uni.m7a_port import weekly_claim as WC
        from sr_od.app.div_uni.m7a_port import weekly_score as WS

        started = _time.time()
        for game in range(1, WEEKLY_MAX_GAMES + 1):
            left = FLOW_TIMEOUT_SECONDS - (_time.time() - started)
            if left <= 0:
                log.warning('差分宇宙：每周目标 %d 未达，但已到总时长上限 %ds ⇒ 结束',
                            target, FLOW_TIMEOUT_SECONDS)
                return False
            cur, total = _read_weekly_from_screen(runner)
            if total <= 0:
                try:
                    _goto_weekly_detail_screen(runner)
                except Exception as exc:              # noqa: BLE001
                    log.debug('差分宇宙：去详情页读分异常：%s', exc)
                cur, total = _read_weekly_from_screen(runner)
            log.info('差分宇宙：本周积分 %d/%d（目标 %d；第 %d 局前，已用 %.0fs）',
                     cur, total, target, game, _time.time() - started)
            _unreadable_here = total <= 0
            if _unreadable_here:
                log.warning('差分宇宙：读不到本周积分 ⇒ %s',
                            '照老行为跑一局' if game == 1 else '不再开新局')
                if game > 1:
                    return True
            elif _weekly_reached(cur, total, target):
                log.info('差分宇宙：本周积分已达目标 %d/%d ≥ %d ⇒ 不再开新局', cur, total, target)
                try:
                    if WS.is_weekly_capped():
                        ok_c, det_c = WC.claim_weekly_rewards()
                        log.info('差分宇宙：每周积分奖励领取 → %s（%s）', ok_c, det_c)
                except Exception as exc:              # noqa: BLE001
                    log.debug('差分宇宙：领取每周奖励异常：%s', exc)
                _back_to_world(runner)
                return True
            if not runner.ensure_ready(ctl, enter_run=True):
                log.warning('差分宇宙：第 %d 局进局失败（ensure_ready enter_run=True）', game)
                return False
            left = FLOW_TIMEOUT_SECONDS - (_time.time() - started)
            ok = runner._our_loop(du, max_minutes=max(1.0, left / 60.0))
            log.info('差分宇宙：第 %d 局结束 ok=%r（已用 %.0fs）', game, ok, _time.time() - started)
            if ok is None:
                log.error('差分宇宙：主循环返回 None（不是 True/False）')
                return False
            if not ok:
                log.warning('差分宇宙：第 %d 局未成功 ⇒ 停止（一条龙会记失败）', game)
                return False
            if _unreadable_here:
                return True
        log.warning('差分宇宙：连打 %d 局仍未达每周积分目标 %d ⇒ 结束（下次一条龙再试）',
                    WEEKLY_MAX_GAMES, target)
        return False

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
