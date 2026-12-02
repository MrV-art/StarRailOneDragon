"""差分宇宙流程的**显式状态机 + 卡住自诊断**（M2）。

为什么需要
----------
2026-11-24 之前的主循环是"看阶段行 → if/elif 分发"，出问题时日志里只有零散几行，
无法回答两个最基本的问题：

1. **现在到底在哪个状态？**（是在等门、在战斗、还是在模态面板里？）
2. **为什么不动？**（是门框没检出、F 提示没出现、还是阶段行读不出来？）

于是每次卡住都要人工猜、重跑、再看。本模块把这两件事显式化：

* ``Machine.update(obs)`` 把"看到的"归纳成 ``(world, task, stage)`` 三元组，
  变化时记录一次转移（带原因）；
* 同一个三元组停留超过该状态的时限 ⇒ 产出 ``StuckReport``，
  内含**耗时 + 所有判据证据 + 推断原因**，并可直接落进 M0 的 session（事件 + 事故快照）。

设计约束
--------
* **纯逻辑**：本模块不做截图、不调 OCR/YOLO、不 sleep —— 观测由调用方填进 ``Obs``。
  这样它可以被离线单元测试完整覆盖（见 ``tools/dbg/fsm_selftest.py``）。
* **判据不重复实现**：证据字段就是线上判据的结果（门框是否通过校验、F 提示是否命中…），
  这里只做"归纳 + 计时 + 归因"，不重新判定。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# 状态词表
# ---------------------------------------------------------------------------
#: 「世界状态」= 游戏界面在哪一屏
WORLD_LAUNCHER = "LAUNCHER"           # 启动器的「点击进入」
WORLD_MAIN = "MAIN_WORLD"             # 主世界（能开手机）
WORLD_LOBBY = "LOBBY"                 # 差分宇宙大厅（divergent_main）
WORLD_MODE_SELECT = "MODE_SELECT"     # 模式选择 / 续档屏
WORLD_IN_RUN = "IN_RUN"               # 局内且阶段行可读
WORLD_IN_RUN_NO_STAGE = "IN_RUN_NO_STAGE"   # 局内但阶段行读不出来（面板/加载/过场）
WORLD_SETTLING = "SETTLING"           # 结算报告页
WORLD_UNKNOWN = "UNKNOWN"

#: 「任务状态」= 在局内正在干什么
TASK_IDLE = "IDLE"
TASK_FIGHTING = "FIGHTING"            # 接敌/战斗中
TASK_PANEL = "PANEL"                  # 有模态界面（选祝福/愿力/站点卡…）
TASK_HUNTING_DOOR = "HUNTING_DOOR"    # 在找出口
TASK_APPROACHING_DOOR = "APPROACHING_DOOR"  # 已看到门/提示，正在进
TASK_DONE = "DONE"                    # 已结束（end_loop）

#: 各状态下"多久没进展就算卡住"（秒）。可按实机调整。
DEFAULT_LIMITS: dict[str, float] = {
    TASK_FIGHTING: 240.0,             # 一场战斗 + 结算，实测 50~90 秒
    TASK_HUNTING_DOOR: 150.0,          # 巡逻 150 秒是设计值
    TASK_APPROACHING_DOOR: 60.0,       # 接近门不该超过 1 分钟
    TASK_PANEL: 90.0,                  # 模态面板最多耗 1.5 分钟
    TASK_IDLE: 120.0,
    WORLD_IN_RUN_NO_STAGE: 90.0,       # 局内看不到阶段行
    WORLD_UNKNOWN: 90.0,
}


@dataclass
class Obs:
    """一次观测 = 调用方把线上判据的结果填进来（不在这里做识别）。"""

    world: str = WORLD_UNKNOWN
    stage_key: Optional[tuple] = None      # (当前, 总数, 位面, 站点)
    stage_text: str = ""
    door_ok: bool = False                  # 门框通过几何校验
    door_size: Optional[tuple] = None      # (w, h)
    f_prompt: bool = False                 # F 交互提示命中
    door_icon: bool = False                # 门图标命中
    enemy: bool = False                    # 敌人名牌命中
    panel: Optional[str] = None            # 命中的面板名（选祝福/点击空白处关闭…）
    action: str = ""
    progress_sig: str = ""                       # 当前正在做的动作（人可读）
    now: float = 0.0                       # 观测时间（默认取 time.monotonic）

    def __post_init__(self) -> None:
        if not self.now:
            self.now = time.monotonic()


def classify_task(obs: Obs) -> str:
    """由观测归纳「任务状态」。优先级：结束 > 面板 > 进门 > 战斗 > 找门。"""
    if obs.world == WORLD_SETTLING:
        return TASK_IDLE
    if obs.panel:
        return TASK_PANEL
    if obs.world not in (WORLD_IN_RUN, WORLD_IN_RUN_NO_STAGE):
        return TASK_IDLE
    if obs.f_prompt or (obs.door_ok and obs.door_icon):
        return TASK_APPROACHING_DOOR
    if obs.enemy:
        return TASK_FIGHTING
    if obs.door_ok:
        return TASK_HUNTING_DOOR           # 看到门但没提示 ⇒ 还在接近/可能是装饰门
    if obs.stage_key is None:
        return TASK_IDLE
    station = obs.stage_key[3] if len(obs.stage_key) > 3 else ""
    if any(k in station for k in ("首领", "战斗", "精英", "转化")):
        return TASK_FIGHTING
    return TASK_HUNTING_DOOR               # 事件/铸造等区：没面板就当作"在找下一步"


@dataclass
class StuckReport:
    """卡住诊断：状态 + 耗时 + 全部判据证据 + 推断原因。"""

    world: str
    task: str
    stage: str
    elapsed: float
    limit: float
    evidence: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    def short(self) -> str:
        return f"{self.world}/{self.task} 卡了 {self.elapsed:.0f}s（上限 {self.limit:.0f}s）"

    def text(self) -> str:
        ev = self.evidence
        lines = [
            f"卡住诊断：{self.short()}",
            f"  阶段={self.stage!r}  门框={'有' if ev.get('door_ok') else '无'}"
            f"  门尺寸={ev.get('door_size')}  F提示={'有' if ev.get('f_prompt') else '无'}"
            f"  门图标={'有' if ev.get('door_icon') else '无'}  敌人={'有' if ev.get('enemy') else '无'}"
            f"  面板={ev.get('panel')!r}",
            f"  最后动作：{ev.get('action') or '（无）'}",
        ]
        if self.reasons:
            lines.append("  可能原因：")
            for r in self.reasons:
                lines.append(f"    - {r}")
        return "\n".join(lines)


class Machine:
    """状态机：归纳观测、记录转移、计时、产出卡住诊断。"""

    def __init__(self, limits: Optional[dict[str, float]] = None, log_fn=None):
        self.limits = dict(DEFAULT_LIMITS)
        if limits:
            self.limits.update(limits)
        self.log = log_fn
        self.world = WORLD_UNKNOWN
        self.task = TASK_IDLE
        self.stage_key: Optional[tuple] = None
        self.since = time.monotonic()
        self.transitions: list[dict] = []
        self.recoveries = 0        # 强制恢复次数（诊断用）
        self._stuck_reported_at: Optional[float] = None
        self._last_obs: Optional[Obs] = None
        #: 2026-12-02（作者裁定 A）：进展指纹（门宽分桶/门态/事件数/阶段行），变了就重置卡住计时
        self._last_sig = ""

    # -- 标识 -----------------------------------------------------------
    @property
    def progress_key(self) -> tuple:
        """"有没有进展"的度量：世界/任务/阶段三元组。"""
        return (self.world, self.task, self.stage_key)

    def elapsed(self, now: Optional[float] = None) -> float:
        return (now or time.monotonic()) - self.since

    # -- 更新 -----------------------------------------------------------
    def update(self, obs: Obs) -> Optional[dict]:
        """喂一次观测；若有状态转移，返回转移记录（否则 None）。"""
        self._last_obs = obs
        new_world = obs.world
        new_task = classify_task(obs)
        new_stage = obs.stage_key
        old = self.progress_key
        # ★ 2026-12-02（作者裁定 A）：**进展信号也重置卡住计时**。
        #   实测（23:51~23:54）：flow 一路成功走近门（门宽 210→910），
        #   但 FSM 状态恒为 IN_RUN/HUNTING_DOOR ⇒ 219 秒后被判"卡住"强制重置，白走一趟。
        #   progress_sig 由调用方按"门宽分桶/门态/事件数/阶段行"算，窗口内一变就算有进展。
        if obs.progress_sig and obs.progress_sig != self._last_sig:
            self._last_sig = obs.progress_sig
            if self.progress_key == old:
                self.since = obs.now
                self._stuck_reported_at = None
        self.world, self.task, self.stage_key = new_world, new_task, new_stage
        if self.progress_key != old:
            self.since = obs.now
            self._stuck_reported_at = None
            rec = {
                "from": (old[0], old[1]),
                "to": (new_world, new_task),
                "stage": obs.stage_text or "",
                "why": obs.action or "",
                "at": obs.now,
            }
            self.transitions.append(rec)
            if self.log:
                self.log(f"状态 {old[0]}/{old[1]} → {new_world}/{new_task}"
                         f"（阶段={obs.stage_text!r}；{obs.action or '无动作说明'}）")
            return rec
        return None

    # -- 卡住判定 -------------------------------------------------------
    def _limit(self) -> float:
        """该状态的时限：任务态与世界态**取较小者**。

        理由：世界态异常（如 ``IN_RUN_NO_STAGE``）往往比任务态更严格 ——
        局内看不到阶段行这件事，90 秒就该报警，不该被 IDLE 的 120 秒盖掉。
        （2026-11-25 离线自测 [4] 就是这样暴露出来的。）
        """
        cands: list[float] = []
        if self.task in self.limits:
            cands.append(self.limits[self.task])
        if self.world in self.limits:
            cands.append(self.limits[self.world])
        return min(cands) if cands else 120.0

    def stuck(self, now: Optional[float] = None) -> Optional[StuckReport]:
        """超过该状态时限就产出诊断（同一段卡住只报一次；恢复后自动重置）。"""
        now = now or time.monotonic()
        el = now - self.since
        limit = self._limit()
        if el < limit:
            return None
        if self._stuck_reported_at is not None:
            return None
        self._stuck_reported_at = now
        obs = self._last_obs or Obs()
        ev = {
            "door_ok": obs.door_ok,
            "door_size": obs.door_size,
            "f_prompt": obs.f_prompt,
            "door_icon": obs.door_icon,
            "enemy": obs.enemy,
            "panel": obs.panel,
            "action": obs.action,
        }
        return StuckReport(
            world=self.world, task=self.task,
            stage=obs.stage_text or "",
            elapsed=el, limit=limit, evidence=ev,
            reasons=self.explain(obs),
        )

    def escalate(self, after: float = 60.0, now: Optional[float] = None) -> bool:
        """卡住诊断报出后，又过了 ``after`` 秒**状态仍没换** ⇒ 需要强制恢复。

        ★ 2026-11-25 12:15 实机暴露的设计缺口：``stuck()`` 每段只报一次，
          而主循环的升级逻辑要求"连续两次卡住" ⇒ 永远凑不齐 ⇒ 诊断只喊不做，
          之后 8 分钟仍在"转 45° + 长距扫场"死循环（阶段一直 2/13）。
        """
        if self._stuck_reported_at is None:
            return False
        return ((now or time.monotonic()) - self._stuck_reported_at) >= after

    def ack_escalation(self) -> None:
        """升级动作执行完清标记：恢复后还能再诊断，也不会重复升级。"""
        self._stuck_reported_at = None

    def restart_clock(self, now: Optional[float] = None) -> None:
        """强制恢复动作执行后**重新计时**（无论恢复是否成功）。

        ★ 2026-11-25 12:23 实机：`_our_re_enter()` 结尾是 ``return self.has_stage_changed()``，
          重进到**同一区域**时阶段没变 ⇒ 返回 False ⇒ 升级块被 if 挡住 ⇒ 计时器没重置 ⇒
          下一次 tick 立刻又报一次卡住（412s），形成"报了→重进→立刻再报"的噪音。
          恢复动作本身就是一次进度尝试，必须重置计时。
        """
        self.since = now or time.monotonic()
        self._stuck_reported_at = None
        self.recoveries += 1

    def explain(self, obs: Obs) -> list[str]:
        """按状态给"为什么不动"的候选原因（给人和给日志看的，不是自动决策）。"""
        out: list[str] = []
        if self.world == WORLD_IN_RUN_NO_STAGE:
            out.append("局内但阶段行读不出来：可能是模态面板没关、过场/加载中，或 OCR 被遮挡")
        if self.task == TASK_HUNTING_DOOR:
            if not obs.door_ok and not obs.f_prompt:
                out.append("门框与 F 提示都没出现：出口不在当前视野（该换位置/长距扫场），"
                           "或这层确实没有随意门")
            elif obs.door_ok and not obs.f_prompt:
                out.append("有门框但无 F 提示：多半是**装饰门**（场景布景），"
                           "或距离太远还没进交互范围")
            elif obs.f_prompt:
                out.append("F 提示在但没进：检查是否被'低频按 F + 冷却'策略挡住，或提示一闪即失")
        if self.task == TASK_FIGHTING:
            if not obs.enemy:
                out.append("无敌人名牌：敌人可能不在视野（转身扫描）、或本区已清空只剩出口")
            else:
                out.append("名牌在但没进战斗：攻击没命中（距离/朝向），或战斗已结束在等结算")
        if self.task == TASK_PANEL:
            out.append(f"模态面板反复命中（{obs.panel!r}）：可能点错位置/选项未确认")
        if not out:
            out.append("判据都正常但阶段没变：可能是过场动画、网络等待，或当前处理器没有出口")
        return out


# ---------------------------------------------------------------------------
# 便捷函数：把 Obs 直接落成 M0 的事件（旁路，未挂载时 no-op）
# ---------------------------------------------------------------------------
def emit_transition(rec: dict) -> None:
    try:
        from sr_od.app.div_uni.m7a_compat.dbg import event

        event("state", name=f"{rec['to'][0]}/{rec['to'][1]}",
              frm=f"{rec['from'][0]}/{rec['from'][1]}",
              stage=rec.get("stage", ""), why=rec.get("why", ""))
    except Exception:                        # noqa: BLE001
        pass


def emit_stuck(rep: StuckReport) -> None:
    try:
        from sr_od.app.div_uni.m7a_compat.dbg import event, snapshot

        event("detect", name="stuck", ok=False, note=rep.short(),
              world=rep.world, task=rep.task, stage=rep.stage,
              elapsed=round(rep.elapsed, 1), reasons=rep.reasons, **rep.evidence)
        snapshot(f"卡住诊断：{rep.short()}")
    except Exception:                        # noqa: BLE001
        pass
