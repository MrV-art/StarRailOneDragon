# -*- coding: utf-8 -*-
"""多判据状态判定器（通用）：**判据表 + 否决表 + 时序滞回**。

为什么有这个模块（2026-12-10 作者提问）：
    「刚刚判断战斗中这么多条件，不会是很多个 if 连起来的吧」
    「网上一般用什么方法来判定符合度…有没有更好的，比如说加权的」
判据一旦变多，`if a: return True` 的链会失控：谁命中的查不到、加一条要改函数、
每加一条都可能误报。这里把它做成**数据**：

    正向判据（任一命中 ⇒ 成立）   加判据 = 加一行
    否决判据（任一命中 ⇒ 不成立）  治"已知反例"（如暂停面板一定不在战斗）
    时序滞回（连续 N 帧 / ≥T 秒才翻转）  治**闪烁**（终结技动画期间判据会瞬间消失）

与项目里其它表（STEPS/EXIT、STATION_PRIORITY、CHOICE_TITLES）同一套路。
权重式融合（对数几率）等有标注数据后再加，见 `docs/多判据合成.md`。

用法：
    battle = StateJudge(CueSet(
        "battle",
        positive=(("skill_point", ("战技点",)), ("turn_action", ("我方行动中", "敌方行动中"))),
        veto=(("pause_panel", ("结束并结算",)),),
    ), hold_frames=2, hold_seconds=1.0)

    r = battle.decide(text)        # 带时序：状态要持续满足才翻转
    r.value                        # 当前判定的状态
    r.cue                          # 本次凭什么判（写日志/排障）
    battle.resolve(text)           # 单帧语义（不滞回；测试用）
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

#: 一组判据：正向 + 否决
CueTable = tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class CueSet:
    """一类状态的判据集合。"""

    name: str
    positive: CueTable
    veto: CueTable = field(default_factory=tuple)


@dataclass(frozen=True)
class JudgeResult:
    """一次判定结果（可读、可记日志）。"""

    value: bool           # 当前状态（已含滞回）
    raw: bool             # 本帧原始结论（未滞回）
    cue: str | None = None    # 命中的正向判据名
    veto: str | None = None   # 命中的否决判据名
    changed: bool = False     # 本次是否翻转了状态


def _first_hit(table: CueTable, text: str) -> str | None:
    for name, keys in table:
        if any(k in text for k in keys):
            return name
    return None


class StateJudge:
    """判据表 + 否决 + 时序滞回的状态判定器（无副作用，可多实例）。"""

    def __init__(self, cues: CueSet, *, hold_frames: int = 2, hold_seconds: float = 1.0,
                 initial: bool = False, clock=time.monotonic):
        self.cues = cues
        self.hold_frames = max(1, int(hold_frames))
        self.hold_seconds = max(0.0, float(hold_seconds))
        self._value = bool(initial)
        self._pending: bool | None = None
        self._pending_count = 0
        self._pending_since = 0.0
        self._clock = clock

    # ------------------------------------------------------------------
    # 单帧语义（不滞回）
    # ------------------------------------------------------------------
    def resolve(self, text: str) -> JudgeResult:
        """看**这一帧**文字：否决优先，其次任一正向命中。不改变内部状态。"""
        text = text or ""
        veto = _first_hit(self.cues.veto, text)
        if veto is not None:
            return JudgeResult(value=False, raw=False, veto=veto)
        cue = _first_hit(self.cues.positive, text)
        return JudgeResult(value=cue is not None, raw=cue is not None, cue=cue)

    # ------------------------------------------------------------------
    # 时序语义（带滞回）
    # ------------------------------------------------------------------
    def decide(self, text: str) -> JudgeResult:
        """看这一帧并**累积**：结论翻转需连续 hold_frames 或持续 hold_seconds。"""
        one = self.resolve(text)
        now = self._clock()
        if one.raw == self._value:
            self._pending = None
            self._pending_count = 0
            return JudgeResult(value=self._value, raw=one.raw, cue=one.cue, veto=one.veto)

        if self._pending != one.raw:
            self._pending = one.raw
            self._pending_count = 1
            self._pending_since = now
        else:
            self._pending_count += 1

        elapsed = now - self._pending_since
        flipped = (self._pending_count >= self.hold_frames) or (elapsed >= self.hold_seconds)
        if flipped:
            self._value = one.raw
            self._pending = None
            self._pending_count = 0
        return JudgeResult(value=self._value, raw=one.raw, cue=one.cue, veto=one.veto,
                           changed=flipped)

    @property
    def value(self) -> bool:
        return self._value

    def reset(self, value: bool = False) -> None:
        self._value = bool(value)
        self._pending = None
        self._pending_count = 0
