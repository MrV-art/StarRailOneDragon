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
    ⑤ 回到大厅              → 完成

判据全部用**已算好的 OCR 行**（`runner._ocr_frame_norm()`）与 `runner._screen_kind()`，
不自己截图/OCR（闸门 ㉖/㉕ 的要求）。
"""
from __future__ import annotations

import time

from sr_od.app.div_uni.m7a_compat import log

#: 大厅左下角「本周积分」标志（归一化；实测图标在 18000/18000 左边）
WEEKLY_BADGE_XY = (0.095, 0.924)
#: 积分奖励页「一键领取」按钮（实测 0.861, 0.672）
CLAIM_BTN_XY = (0.861, 0.672)
#: 积分奖励页右上 X（实测 0.945, 0.293）
PANEL_CLOSE_XY = (0.945, 0.293)
#: 「获得物品」弹窗：点空白处关闭
BLANK_XY = (0.50, 0.90)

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


def _click_norm(xy) -> None:
    from sr_od.app.div_uni.m7a_port import runner

    runner._send_click_norm(xy[0], xy[1])    # noqa: SLF001


def _kind() -> str:
    from sr_od.app.div_uni.m7a_port import runner

    return runner._screen_kind()             # noqa: SLF001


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


def claim_weekly_rewards(dry: bool = False) -> tuple[bool, str]:
    """闭环领取本周积分奖励。返回 ``(ok, detail)``。

    :param dry: True = 只读（不点任何按钮），只报告"会怎么做"，供测试/影子模式用。
    """
    from sr_od.app.div_uni.m7a_port import weekly_score as WS

    if _kind() != "du_home":
        return False, "不在大厅（界面=%r）⇒ 不领奖" % (_kind(),)
    if not WS.is_weekly_capped():
        return True, "本周积分未满（%s）⇒ 无需领奖" % (WS.describe(),)

    log.info("本周积分已满 ⇒ 打开领奖面板")
    if dry:
        return True, "[dry] 会点左下角标志 → 一键领取 → 关弹窗 → 关面板"

    _click_norm(WEEKLY_BADGE_XY)
    if not _wait_for(is_reward_panel):
        return False, BLOCKED_NO_PANEL
    if not has_claim_button():
        # 已经领过（10 个勾、无按钮）⇒ 只剩关面板
        log.info("领奖面板：没有「一键领取」⇒ 视为已领过，直接关面板")
        _click_norm(PANEL_CLOSE_XY)
        if _wait_for(lambda: _kind() == "du_home"):
            return True, "已领过（无「一键领取」）⇒ 关面板回大厅"
        return False, BLOCKED_NOT_BACK_HOME

    log.info("领奖面板：点「一键领取」")
    _click_norm(CLAIM_BTN_XY)
    if not _wait_for(is_claim_popup, timeout=8.0):
        return False, BLOCKED_POPUP

    log.info("获得物品弹窗 ⇒ 点空白关闭")
    _click_norm(BLANK_XY)
    if not _wait_for(lambda: is_reward_panel() and not has_claim_button(), timeout=8.0):
        return False, BLOCKED_NO_CLAIM_BTN

    log.info("已领完且按钮消失 ⇒ 关面板")
    _click_norm(PANEL_CLOSE_XY)
    if not _wait_for(lambda: _kind() == "du_home", timeout=8.0):
        return False, BLOCKED_NOT_BACK_HOME
    return True, "本周积分奖励已领取（一键领取 → 获得物品 → 关闭 → 回大厅）"
