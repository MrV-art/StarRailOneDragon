# -*- coding: utf-8 -*-
"""差分宇宙「本周积分奖励」闭环领取（作者 2026-12-14）。

作者原话：
    「看到左下角这个标志了吗」→「**这个标志是可以点的，点了会跳到领取每周奖励**」

实机素材（`tests/data/`，都是真机 4K 帧）：
    du_weekly_home_capped.png      大厅左下角：`18000/18000` + 红点（积分已满）
    du_weekly_reward_panel.png     积分奖励页·**未领**：`一键领取` + 10 个红点 + 右上 `8/12`
    du_weekly_claim_items.png      「获得物品」弹窗（点完一键领取）
    du_weekly_reward_claimed.png   积分奖励页·**已领**：10 个勾、**无「一键领取」**、右上 `12/12`

闭环（每一步都必须看到预期界面变化，否则报 BLOCKED，不谎报成功）：
    ① 大厅且积分已满        → 点左下角标志
    ② 看到「积分奖励」页     → 点「一键领取」
    ③ 看到「获得物品」弹窗   → 点空白关闭
    ④ 回到积分奖励页且**无「一键领取」** → 点右上 X
       ★ 2026-12-17（沉浸器达上限 ⇒「一键领取」自动跳过 1800 档、其余照领，按钮仍在）：
       作者「星琼领了就行」⇒ 判据 = **星琼档 + 7200 星轨通票(灰票) + 18000 档已领**（`required_tiers_claimed`）
    ⑤ 回到大厅              → 完成

判据全部用**已算好的 OCR 行**（`runner._ocr_frame_norm()`）与 `runner._screen_kind()`，
不自己截图/OCR（闸门 ㉖/㉕ 的要求）。
"""
from __future__ import annotations

import time

from sr_od.app.div_uni.m7a_compat import log

#: 大厅左下角「本周积分」标志（归一化；实测图标在 18000/18000 左边）
WEEKLY_BADGE_XY = (0.095, 0.924)
#: 指南 → 旷宇纷争 → 差分宇宙 **详情页** 上的「周期积分 18000/18000」（归一化；实测 2026-12-24）
#:   ★ 点它同样打开「积分奖励」页（与大厅左下角徽章同一个面板）——作者 2026-12-24 确认。
DETAIL_SCORE_XY = (0.287, 0.828)
#: 积分奖励页「一键领取」按钮（实测 0.861, 0.672）
CLAIM_BTN_XY = (0.861, 0.672)
#: 积分奖励页右上 X（实测 0.945, 0.293）
PANEL_CLOSE_XY = (0.945, 0.293)
#: 「获得物品」弹窗：点空白处关闭
BLANK_XY = (0.50, 0.90)
#: ★ 2026-12-30（优化 15 / b）：「提示：背包内×持有数量已达上限。」弹窗的 **X**（实测 6264_135624.jpg → 0.762, 0.353）
CAP_PROMPT_CLOSE_XY = (0.762, 0.353)

#: 具名终态（失败必须能一眼看出卡在哪一步）
BLOCKED_NO_PANEL = "BLOCKED_WEEKLY_NO_PANEL"
BLOCKED_NO_CLAIM_BTN = "BLOCKED_WEEKLY_NO_CLAIM_BTN"
BLOCKED_POPUP = "BLOCKED_WEEKLY_POPUP"
BLOCKED_NOT_BACK_HOME = "BLOCKED_WEEKLY_NOT_BACK_HOME"


def _rows(rows=None):
    if rows is not None:
        return rows
    from sr_od.app.div_uni.m7a_port import runner

    return runner._ocr_frame_norm()          # noqa: SLF001


def _join(rows) -> str:
    return "".join((t or "") for (t, _x, _y) in rows)


#: 10 张档位卡的几何（归一化）：卡中心 x 起点 / 间距 / 卡面 y 范围（实测 1920 帧与 4K 帧都对齐）
TIER_CX0 = 0.0802
TIER_CX_STEP = 0.08965
TIER_ROW_Y = (0.415, 0.545)
#: 未领卡片右上角有红 `!` 徽章（实测占比：未领 0.021~0.034、已领 0.0）
RED_BADGE_MIN_RATIO = 0.01
#: 用户 2026-12-17：「只要**星琼**和 **18000** 那个档位的东西领了就行，都不会溢出的」
#:   + 同日追加：「再加个检测抽卡的那个车票吧，就是**灰色的那个通票**」（星轨通票，7200 档）
#:   卡序：0=1800 沉浸器 · 1=3600 星琼120 · 3=7200 星轨通票(灰票) · 6=12600 星琼105 · 9=18000
REQUIRED_TIER_INDEXES = (1, 3, 6, 9)


def unclaimed_tier_indexes(frame=None) -> list:
    """读「积分奖励」页的 10 张档位卡：返回**带红 `!`（未领）**的档位下标。"""
    import cv2

    if frame is None:
        from sr_od.app.div_uni.m7a_port import runner

        frame = runner._frame_grab()             # noqa: SLF001
    if frame is None:
        return []
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    y0, y1 = int(TIER_ROW_Y[0] * h), int(TIER_ROW_Y[1] * h)
    out = []
    for i in range(10):
        cx = TIER_CX0 + i * TIER_CX_STEP
        x0, x1 = int((cx - 0.030) * w), int((cx + 0.045) * w)
        roi = hsv[y0:y1, x0:x1]
        m = (cv2.inRange(roi, (0, 120, 120), (12, 255, 255))
             | cv2.inRange(roi, (168, 120, 120), (180, 255, 255)))
        if float((m > 0).mean()) >= RED_BADGE_MIN_RATIO:
            out.append(i)
    return out


def required_tiers_claimed(frame=None) -> bool:
    """用户口径：**星琼档（3600/12600）+ 7200 星轨通票（灰票）+ 18000 档**都领了就算成功（它们不会溢出）。

    ★ 2026-12-17 实机：沉浸器到上限 12 时「一键领取」自动跳过 1800 档（沉浸器×4）、其余照领
      ⇒ 9 档 ✓ + 1800 红 `!`、「一键领取」仍在。用户：「星琼领了就行，其它溢出就溢出」。
    """
    try:
        un = unclaimed_tier_indexes(frame)
    except Exception:                    # noqa: BLE001
        return False
    return not any(i in REQUIRED_TIER_INDEXES for i in un)

def is_reward_panel(rows=None) -> bool:
    """是不是「积分奖励」页（未领/已领都算）。"""
    j = _join(_rows(rows))
    return "积分奖励" in j and ("一键领取" in j or "规则说明" in j or "当前积分" in j)


def has_claim_button(rows=None) -> bool:
    """还有「一键领取」按钮 ⇒ 有奖可领（已领过时这个按钮会消失）。"""
    return "一键领取" in _join(_rows(rows))


def is_claim_popup(rows=None) -> bool:
    """"获得物品"弹窗（点完一键领取后出现，底部写「点击空白处关闭」）。"""
    j = _join(_rows(rows))
    return "获得物品" in j and "点击空白处关闭" in j


def is_cap_prompt(rows=None) -> bool:
    """「提示：背包内<物品>持有数量已达上限。」弹窗（满溢档领不了 ⇒ 点一键领取弹这个，而不是「获得物品」）。

    ★ 2026-12-30（优化 15 / b）：实机 13:56:24 帧 `6264_135624.jpg` —— 只剩 9000 档（50 助燃券，背包已满）
    未领，点「一键领取」弹的是这个「提示」（清理 / 前往使用），旧代码等「获得物品」8 s 超时 ⇒
    又被提示框盖住读不到面板 ⇒ `BLOCKED_WEEKLY_POPUP`（其实必需档全领了）。
    """
    j = _join(_rows(rows))
    return ("提示" in j) and ("数量已达上限" in j)


def _click_norm(xy) -> None:
    from sr_od.app.div_uni.m7a_port import runner

    runner._send_click_norm(xy[0], xy[1])    # noqa: SLF001


def _kind() -> str:
    from sr_od.app.div_uni.m7a_port import runner

    return runner._screen_kind()             # noqa: SLF001


def _at_score_screen() -> bool:
    """是不是「能读到本周积分」的两屏之一：大厅 du_home / 指南→差分宇宙详情页 guide。"""
    return _kind() in ("du_home", "guide")


def _wait_for(pred, timeout=6.0, interval=0.6) -> bool:
    """等一个判据成立（最多 timeout 秒）。

    ★ 2026-12-16（B · BLOCKED_WEEKLY_NO_PANEL 根因）：**每轮先作废 P1 观测快照**。
    投完「本周积分」徽章后等「积分奖励」页：`_rows()` → `runner._ocr_frame_norm()` →
    `_frame_grab()`，而 P1 的 `_OBS` 一步内复用同一帧（只有输入动作才作废）。
    点完徽章那一下作废过一次 ⇒ **第一轮**抓到「面板还没弹出」的帧并被缓存 ⇒
    后面每一轮都读这同一帧 ⇒ 永远 False ⇒ 6 秒后 BLOCKED_WEEKLY_NO_PANEL。
    实机 15:12：`点徽章 15:12:02.86 → 判 15:12:09.50`（= 6.0 秒超时 + 一次 OCR）。
    （P1 之前没有快照、每轮都新抓 ⇒ 12-14 那次能过；12-15 引入 P1 后成了回归。）
    """
    from sr_od.app.div_uni.m7a_port import runner as _R

    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            _R._obs_invalidate()   # noqa: SLF001 — ★ 每轮重抓一帧（否则一直读同一张快照）
            if pred():
                return True
        except Exception as exc:             # noqa: BLE001
            log.debug("等待判据异常：%s", exc)
        time.sleep(interval)
    return False


def claim_weekly_rewards(dry: bool = False, badge_xy=None) -> tuple[bool, str]:
    """闭环领取本周积分奖励。返回 ``(ok, detail)``。

    :param dry: True = 只读（不点任何按钮），只报告"会怎么做"，供测试/影子模式用。
    :param badge_xy: 点哪个坐标开「积分奖励」面板（归一化）；None=按当前屏自动选——
        大厅 `du_home` 用 WEEKLY_BADGE_XY，指南→差分宇宙详情页 `guide` 用 DETAIL_SCORE_XY。
    """
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    _k = _kind()
    if _k not in ("du_home", "guide"):
        return False, "不在大厅/差分宇宙详情页（界面=%r）⇒ 不领奖" % (_k,)
    if badge_xy is None:
        badge_xy = WEEKLY_BADGE_XY if _k == "du_home" else DETAIL_SCORE_XY
    if not WS.is_weekly_capped():
        return True, "本周积分未满（%s）⇒ 无需领奖" % (WS.describe(),)

    log.info("本周积分已满 ⇒ 打开领奖面板（%s）", "大厅" if _k == "du_home" else "指南详情页")
    if dry:
        return True, "[dry] 会点标志 → 一键领取 → 关弹窗 → 关面板（坐标 %r）" % (badge_xy,)

    _click_norm(badge_xy)
    if not _wait_for(is_reward_panel):
        return False, BLOCKED_NO_PANEL
    if not has_claim_button():
        # 已经领过（10 个勾、无按钮）⇒ 只剩关面板
        log.info("领奖面板：没有「一键领取」⇒ 视为已领过，直接关面板")
        _click_norm(PANEL_CLOSE_XY)
        if _wait_for(_at_score_screen):
            return True, "已领过（无「一键领取」）⇒ 关面板回大厅"
        return False, BLOCKED_NOT_BACK_HOME

    log.info("领奖面板：点「一键领取」")
    _click_norm(CLAIM_BTN_XY)
    if not _wait_for(is_claim_popup, timeout=8.0):
        # ★ 2026-12-30（优化 15 / b，作者「ab都做」）：先看是不是**「背包内×持有数量已达上限」提示框**
        #   （满溢档领不了）—— 点它的 X 关掉，再按「必需档已领」判定（照旧关面板返回成功）。
        if is_cap_prompt():
            log.info("一键领取弹了「数量已达上限」提示（满溢档领不了）⇒ 点 X 关掉，再按必需档判")
            _click_norm(CAP_PROMPT_CLOSE_XY)
            _wait_for(is_reward_panel, timeout=4.0)
            if is_reward_panel() and required_tiers_claimed():
                _click_norm(PANEL_CLOSE_XY)
                if not _wait_for(_at_score_screen, timeout=8.0):
                    return False, BLOCKED_NOT_BACK_HOME
                return True, "本周积分奖励：已领（满溢档弹「数量已达上限」已关；星琼+18000 已领）"
        # ★ 2026-12-17（沉浸器达上限）：只剩溢出的 1800 档时，点了「一键领取」**不弹窗**（无可领）。
        #   作者「星琼领了就行，其它溢出就溢出」⇒ 沉浸器已 12/12 时视为无可领，直接关面板。
        if is_reward_panel() and required_tiers_claimed():
            log.info("一键领取后没弹窗，且星琼档 + 18000 档已领 ⇒ 只剩溢出档，视为无可领")
            _click_norm(PANEL_CLOSE_XY)
            if not _wait_for(_at_score_screen, timeout=8.0):
                return False, BLOCKED_NOT_BACK_HOME
            return True, "本周积分奖励：无可领（星琼+18000 已领；溢出档跳过）"
        return False, BLOCKED_POPUP

    log.info("获得物品弹窗 ⇒ 点空白关闭")
    _click_norm(BLANK_XY)
    if not _wait_for(lambda: is_reward_panel() and not has_claim_button(), timeout=8.0):
        # ★ 2026-12-17（**部分领取**）：一键领取自动跳过溢出的沉浸器（1800 档）⇒ 按钮不消失。
        #   沉浸器 12/12 满 ⇒ 视为成功（星琼等其余档已领），关面板回大厅。
        if is_reward_panel() and required_tiers_claimed():
            log.info("一键领取完成（**部分领取**：溢出档被跳过）；星琼档 + 18000 档已领")
            _click_norm(PANEL_CLOSE_XY)
            if not _wait_for(_at_score_screen, timeout=8.0):
                return False, BLOCKED_NOT_BACK_HOME
            return True, "本周积分奖励已领取（星琼+18000 已领；溢出档跳过）"
        return False, BLOCKED_NO_CLAIM_BTN

    log.info("已领完且按钮消失 ⇒ 关面板")
    _click_norm(PANEL_CLOSE_XY)
    if not _wait_for(_at_score_screen, timeout=8.0):
        return False, BLOCKED_NOT_BACK_HOME
    return True, "本周积分奖励已领取（一键领取 → 获得物品 → 关闭 → 回大厅）"
