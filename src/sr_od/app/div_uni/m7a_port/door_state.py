# -*- coding: utf-8 -*-
"""随意门「睁眼/闭眼」的**状态机 + 滞回**（作者 2026-12-01 拍板）。

为什么需要它（今天的实机证据）
--------------------------------
同一扇门、同一区域，读数在 open/closed 之间反复横跳：
    17:17 连续 6 步 open（门 235→295px）
    17:18 判 closed（阮・梅 ./ 角色挡住左眼）
    17:19 抓帧重判 → open
    17:48 又判 closed
证据帧 `debug/frames/20261201/0001_174815.jpg` 重放显示：**两只白眼肉眼完整可见**，
但旧判据只数到 1 只（左眼被阮・梅的头压掉一角，面积 1272 < 下限 3128）。

核心认识（作者原话）：「门的睁/闭是准静态状态」⇒ 逐帧独立判断本身就不合适。

设计要点（全部由作者确认）
--------------------------
1. **不对称证据强度**：看见眼睛＝强证据（立即 open）；没看见＝弱证据（要连续几次才承认 closed）。
2. **记忆寿命 10 秒**；**7 条失效条件**任一命中即清零（见 `_reset_reasons`）。
3. **遮挡检测**：门下半部分出现大量"非门色"像素 ⇒ 视为可能被挡 ⇒ 判 unknown（不判 closed）。
4. 分数饱和 ±3，饱和后每 5 秒向 0 衰减 1（防永久锁死）。

对外只有一个入口 :func:`decide`（纯函数 + 一个记忆对象），便于离线回归。
"""

from __future__ import annotations

import time

#: 眼睛面积占门框面积的下限。实测被遮挡的左眼为 1272/156420 = 0.008，
#: 旧值 0.02 会把它筛掉 ⇒ 降到 0.006（再低会放进小块高光）。
EYE_AREA_MIN_RATIO = 0.006
#: 两眼球半径比范围（防一大一小凑对）
EYE_RADIUS_RATIO = (0.45, 2.2)
#: 两眼球中心 y 差上限（占门框高）
EYE_Y_DIFF_MAX = 0.18
#: 两眼球水平间距范围（以平均半径为单位）
EYE_SPACING_IN_R = (1.2, 4.0)
#: 眼球中心必须在门框**上 60%**（门眼睛不会贴底）
EYE_MAX_Y_RATIO = 0.60

#: 遮挡判定：门框下半部分"非门色"像素占比达到该值 ⇒ 认为可能被挡
OCCLUDE_MIN_RATIO = 0.18

#: 记忆寿命（**观测次数**，作者 2026-12-01 定案："单步调试时当作时间停止"）
#: 连续这么多次没看到门/证据 ⇒ 清零。用"次数"而不是"秒"的原因：
#:   · 单步调试每步间隔 30~65 秒，按秒算等于每步都清零（记忆形同虚设）；
#:   · 用次数则连续自动跑（≈10 秒/步）与单步调试（≈60 秒/步）**同一个参数**都成立；
#:   · 而且回放同一串帧，结果永远一致（不依赖跑多快）。
MEM_TTL_STEPS = 6
#: 墙钟兜底（秒）：只防"游戏卡死/挂机"，正常调试不会触发
MEM_TTL_WALL = 300.0
#: 分数饱和
SCORE_CAP = 3
#: 看见眼睛（强证据）一次就得的分
SCORE_EYE_HIT = 2
#: 门体在但未见眼（弱证据）每次扣的分
SCORE_NO_EYE = -1
#: 判 open / closed 的阈值
OPEN_SCORE = 1
CLOSED_SCORE = -1
#: 饱和后衰减：每这么多次观测向 0 走 1 分（同样不依赖墙钟）
DECAY_EVERY_STEPS = 10


class DoorStateMemory:
    """门状态记忆（滞回）。每个单步会话一个实例即可。"""

    def __init__(self) -> None:
        self.score = 0
        self.state = "unknown"
        self.ts = 0.0
        self.kind = ""
        self.stage = ""
        self.fp: tuple[int, int] | None = None      # (宽, 中心x)
        self.rule = ""
        self.idle_steps = 0          # 连续没证据的观测次数
        self.decay_steps = 0         # 距上次衰减的观测次数

    # ---------- 失效 ----------

    def reset(self, why: str) -> None:
        self.score = 0
        self.state = "unknown"
        self.rule = f"reset:{why}"
        self.fp = None
        self.idle_steps = 0
        self.decay_steps = 0

    def _invalidate(self, kind: str, stage: str, fp, now: float,
                    prompt_whitelist: bool) -> str | None:
        """返回失效原因（None=不清零）。**7 条条件**见模块文档。"""
        if prompt_whitelist:
            return "f_prompt"                 # ⑥ 已贴到门口，门状态不再需要
        if self.kind and kind and kind != self.kind:
            return "ui_kind"                  # ③ 界面类型变了（做事件/选卡之后）
        if self.stage and stage and stage != self.stage:
            return "stage"                    # ② 换区/换位次
        if self.fp and fp:
            w0, c0 = self.fp
            w1, c1 = fp
            if w0 and abs(w1 - w0) / float(w0) > 0.60:
                return "width_jump"           # ④ 门宽变化 >60%
            if abs(c1 - c0) > 200:
                return "center_jump"          # ④ 门中心位移 >200px
        # ⑤ 记忆寿命：**按观测次数**（单步调试时"时间停止"），墙钟只作卡死兜底
        if self.idle_steps >= MEM_TTL_STEPS:
            return "ttl_steps"
        if self.ts and (now - self.ts) > MEM_TTL_WALL:
            return "ttl_wall"
        return None

    # ---------- 观测 ----------

    def observe(self, *, has_eyes: bool, door_body: bool, occluded: bool,
                box=None, kind: str = "", stage: str = "",
                prompt_whitelist: bool = False, now: float | None = None):
        """喂一次观测，返回 ``(state, rule)``。

        :param has_eyes: 门框里是否数到成对眼球（强证据）
        :param door_body: 是否找到门体（粉色本体）
        :param occluded: 是否判定"可能被挡"（门下半部分非门色像素多）
        :param box: 门框 ``((x1,y1),(x2,y2))``，用于指纹
        """
        now = time.monotonic() if now is None else now
        fp = None
        if box is not None:
            fp = (int(box[1][0] - box[0][0]), int((box[0][0] + box[1][0]) / 2))

        why = self._invalidate(kind, stage, fp, now, prompt_whitelist)
        if why:
            # ★ 2026-12-01：**失效这一轮就到此为止**（返回 unknown），
            #   不要在同一次调用里继续按旧证据加减分 —— 否则 reset 的语义会被覆盖
            #   （实测：先 reset 再扣 −1，rule 被改写成 no_eye，调用方看不出"刚刚清零了"）。
            # ★ 2026-12-21（run51 两次强制重置的根因）：门步×2 后一步走 1.4~2.0s ⇒ 门宽/门心大跳
            #   （294→581 width_jump +98%、581→815 center_jump >200px）⇒ 每一步都 reset→unknown ⇒
            #   flow 进「盲走」0.5s 小步 ⇒ 门出视野 ⇒ 战斗分支走位 ⇒ 卡 8 步 ⇒ 强制重置（~12.6 min）。
            #   看见眼睛＝**强证据**（模块文档第 1 条）：只有「场景真的变了」（ui_kind/stage/f_prompt）
            #   才清零判 unknown；**跳变/超时类失效**照记 reset:*（分数/指纹清零），但本轮按眼前这双
            #   眼睛判 open（落到下面 has_eyes 分支，rule 改回 eyes）。
            _keep_open = bool(has_eyes) and why in ("width_jump", "center_jump",
                                                    "ttl_steps", "ttl_wall")
            self.reset(why)
            self.ts = now
            self.kind = kind or self.kind
            self.stage = stage or self.stage
            if fp:
                self.fp = fp
            if not _keep_open:
                return "unknown", self.rule

        # ① 看过眼睛＝强证据 ⇒ 立刻 open（不管之前记忆）
        if has_eyes:
            self.score = min(SCORE_CAP, max(self.score, 0) + SCORE_EYE_HIT)
            self.state = "open"
            self.rule = "eyes"
        elif door_body and occluded:
            # ③ 门体在 + 可能被挡 ⇒ 不扣分、不判闭眼，只说 unknown
            self.state = "unknown"
            self.rule = "occluded"
        elif door_body:
            # ② 门体在但没眼（弱证据）⇒ 扣分
            self.score = max(-SCORE_CAP, self.score + SCORE_NO_EYE)
            self.state = "closed" if self.score <= CLOSED_SCORE else (
                "open" if self.score >= OPEN_SCORE else "unknown")
            self.rule = "no_eye"
        else:
            # 没门体：不动分数（走"没门"分支）
            self.state = "unknown"
            self.rule = "no_body"

        # 饱和衰减（防永久锁死）
        if abs(self.score) >= SCORE_CAP:
            self.decay_steps += 1
            if self.decay_steps >= DECAY_EVERY_STEPS:
                self.decay_steps = 0
                self.score -= 1 if self.score > 0 else -1

        # 计数：本次是否看到了"门相关证据"（有门体或眼睛才算活）
        if has_eyes or door_body:
            self.idle_steps = 0
        else:
            self.idle_steps += 1

        self.ts = now
        self.kind = kind or self.kind
        self.stage = stage or self.stage
        if fp:
            self.fp = fp
        return self.state, self.rule
