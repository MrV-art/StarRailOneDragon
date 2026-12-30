# -*- coding: utf-8 -*-
"""进入差分宇宙的导航流程（我们自己的实现，替代 M7A 的 screens.json 状态机）。

真实路径（2026-11-22 实机标定，与我们旧脚本 ``div_uni_auto.enter_via_guide`` 一致）
--------------------------------------------------------------------------------
    任意界面
      ├─ ESC            → 手机菜单（右侧面板出现「指南」）
      ├─ 点「指南」      → 星际和平指南（默认停在「生存索引」页）
      ├─ 点顶部第 3 个图标（**星球/土星形，带红点** = 「旷宇纷争」页签）
      ├─ 点「差分宇宙」  → 差分宇宙详情
      ├─ 点「前往参与」  → 差分宇宙主界面
      └─ 有「继续进度」点它；否则「开始游戏」→「周期演算」→「继续进度 / 开始挑战」

关键坐标说明
------------
星球页签是**图标**，OCR 认不出，只能用固定位置点：
    旧脚本给的是物理坐标 ``(1200, 420)``（4K 屏）；
    按 4K→1920 标准换算 = ``(600, 210)``，实机截图核对一致（图标中心正落在该点）。
所以 ``GUIDE_PLANET_STD`` 是**标准坐标**，与 compat 层的坐标系一致，不需要再换算。

⚠️ 换分辨率/换 UI 版本时需要重新标定这一个坐标（其它步骤都是 OCR，不受影响）。
"""

from __future__ import annotations
from sr_od.app.div_uni.m7a_port.ocr_text import normalize

import time
from typing import Optional

from sr_od.app.div_uni.m7a_compat import auto, log, screen

#: 界面上的关键文本 + 建议的 OCR 裁剪区（None = 全屏）。
#: 裁剪能把单次 OCR 从 ~2.8 s 压到 ~0.5-1 s，实机必需。
TEXTS: dict[str, tuple[tuple[str, ...], Optional[tuple[float, float, float, float]]]] = {
    # 启动器画面的「点击进入」
        # ★★ 实机 00:11 定案（OCR 的"上下文"规律）：
    #   全屏 OCR 读成 '点击进'（少一个字，0.999 但匹配不上）；
    #   底部整条 25% 带 → 读出 '点击进入'（0.997 ✓）；
    #   太窄的紧裁剪（如 x 0.25~0.75、y 0.78~0.93）→ 直接读不到。
    #   ⇒ 入口类文字一律用"整条带"裁剪，不要用紧框。
    "click_enter": (("点击进入", "点击开始游戏", "进入游戏"), (0.0, 0.75, 1.0, 0.25)),
    # 手机菜单右侧面板
    "guide": (("指南",), (0.62, 0.55, 0.33, 0.40)),
    # 旷宇纷争页里的差分宇宙入口
    # ★ 2026-11-22 实机：左边列表项在 x≈0.175，裁剪区左边界必须 < 0.17，
    #   否则「差分宇宙」被裁掉（实测 0.20 就漏了）。
    "divergent": (("差分宇宙",), (0.08, 0.15, 0.87, 0.70)),
    # ★ 2026-12-16（实机 22:46 + 探针 23:37）：点「差分宇宙」成功后右侧详情切到差分宇宙 ⇒ 出现
    #   「前往模拟宇宙」+「乐园漫记」（此时左侧仍有「差分宇宙」）；而没选中时（默认选中货币战争）
    #   右侧是「入画奇航 / 未解锁」，右下「前往参与」**一直都在** ⇒ 不能拿 participate 当"下一个节点"。
    "du_detail": (("前往模拟宇宙",), (0.08, 0.15, 0.87, 0.70)),
    # 详情页**右下角**的「前往参与」（实机标准坐标约 (1490,880) ⇒ 0.78,0.81）
    "participate": (("前往参与",), (0.60, 0.68, 0.39, 0.27)),
    # 差分宇宙主界面（开始游戏在左下、继续进度在中间）
    # ★ 实机：主界面「开始游戏」在**右下角**（标准坐标 ≈ (1495,985)）
    "start": (("开始游戏",), (0.55, 0.70, 0.44, 0.29)),
    "continue": (("继续进度",), (0.25, 0.50, 0.65, 0.45)),
    # 模式选择
    "mode_normal": (("常规演算",), (0.15, 0.25, 0.60, 0.65)),
    "mode_cycle": (("周期演算",), (0.15, 0.25, 0.60, 0.65)),
    # ★ 实机：周期演算详情页右下角的按钮是「启动「差分宇宙」」，不是「开始挑战」
    # 常规演算在拟合等级满级后只给「进入星阶模式」（难度6），必须一起认
    "challenge": (("启动「差分宇宙」", "进入星阶模式", "启动", "开始挑战"), (0.50, 0.72, 0.49, 0.27)),
    # 局内暂停面板（ESC 打开）
    # ★ 实机 00:36 标定：暂停面板按钮在**右侧一列**
    #   暂离 @(1350,897) / 结束并结算 @(1392,982)
    #   原来 crop x 上限 0.15+0.45=0.60(=1152px) 根本不含这一列 ⇒ 永远点不到。
    "settle": (("结束并结算", "结束"), (0.60, 0.84, 0.36, 0.12)),
    "leave": (("暂离",), (0.60, 0.76, 0.36, 0.10)),
    "confirm2": (("确定", "确认"), (0.40, 0.55, 0.45, 0.40)),
    "confirm": (("确定", "确认"), None),
    # 结算报告页（结束并结算之后）：底部「返回主界面」，实测 @(860,875)
    # ★★ 实机 00:52 第三次踩同一个坑：文字在 y 961~990，而 (0.76,0.14) 只到 972 ⇒ 切一半读不出。
    #   口径定为「宁宽勿窄」：只要不把目标切边，宽一点只多花 0.1 秒，读不出要白折腾几分钟。
    "return_main": (("返回主界面",), (0.20, 0.70, 0.60, 0.25)),
    # 星阶/常规结算确认框（实机 21:58：\u300c智瞳已完全熄灭 / 通关失败不熄灭智瞳 / 确认结算\u300d）
    # ★ 实机 21:59：按钮文字在 y≈990~1013，裁剪底边必须 >1020（(0.70,0.22) 到 994 切掉了）
    "confirm_settle": (("确认结算",), (0.30, 0.82, 0.45, 0.14)),
}

#: 点后复查的「预期下一个节点」（作者 2026-12-16 选 A）：key → 点了它之后应当出现的 TEXTS 键。
#: 任一个能在屏幕上看到 ⇒ 成功（与「原文字消失」并列，但优先）。
#: 由来：实机 22:14 点「差分宇宙」成功换页后，详情页**标题**里也有「差分宇宙」——
#:   旧逻辑「同一文字消失才成功 / 框移了=框漂」把标题框当成漂移 ⇒ 按 (211,312) 再点 ⇒ 入口失败。
NEXT_SEEN: dict[str, tuple[str, ...]] = {
    "divergent": ("du_detail",),              # 详情切到差分宇宙：出现「前往模拟宇宙」（不是「前往参与」——它在货币战争页也在）
    "participate": ("start", "continue"),      # 进大厅：开始游戏 / 继续进度
    "start": ("mode_normal", "mode_cycle"),    # 进模式选择页
    "mode_normal": ("challenge",),
    "mode_cycle": ("challenge",),
}

#: 星球（旷宇纷争）页签的标准坐标 —— 图标无文字，只能固定点
# ★ 2026-12-10 实机重标：4K 实测中心 (1153,407) ⇒ 标准坐标 (576,203)。
#   旧值 (600,210) 换算 4K 是 (1200,420)，偏 47px（约半个图标宽）⇒ 会点空；
#   点空后界面不变，表驱动会误当成「已到下一状态」，形成 world↔menu 死循环。
GUIDE_PLANET_STD = (576, 203)

#: 模式选择页两张卡片的固定标准坐标（实机 21:27 OCR 实测：常规演算 y=321、周期演算 y=528）
#: ★ 不能用 _click_text：OCR 常把「周期演算」与下方「周期演算已完成」并成一个框，
#:   点下去会落在两行之间（实测 y=603 ⇒ 点空，页面不动）。
MODE_CARD_STD = {"cycle": (591, 528), "normal": (591, 321)}

#: 子页名 → TEXTS 的键
MODE_TEXT = {
    "divergent_mode_select_normal": "mode_normal",
    "divergent_mode_select_cycle": "mode_cycle",
}


# ---------------------------------------------------------------------------
# 基础动作
# ---------------------------------------------------------------------------
def _click_text(key: str, timeout: float = 8.0, interval: float = 0.8,
                threshold: float = 0.85, verify_wait: float = 0.8,
                max_clicks: int = 3) -> bool:
    """按 ``TEXTS[key]`` 找文本并点击（走桥接层，标准坐标 → 真实坐标）。

    ★ 2026-12-16 规范「**点后复查**」（实机 12:44 踩过：OCR 把「指南」框读偏到
      (1229,796)，按框中心点空、界面没动 —— 后面一路找「差分宇宙」白耗 10 秒才报错）：
      ★ 2026-12-16 A：**先**看预期下一个节点（`NEXT_SEEN[key]` 任一个出现 ⇒ 成功），
      没有才回退「原文字消失 / 框漂 / 点空」判据（同一文字可能在新页面再现，如标题）。
      1. 点完**必须**再看一眼：同一裁剪区再 OCR 一次同一文字；
      2. 文字消失 ⇒ 页面动了 ✓；框换位置 ⇒ 上次的框是漂的 ⇒ 按**新框**重点；
      3. 同一个框还在（界面没动）⇒ 判「点空」⇒ 再点；最多 ``max_clicks`` 次；
      4. 还是点不动 ⇒ warning + 返回 False（**不许静默当成功**）。
    """
    texts, crop = TEXTS[key]
    kwargs = {"crop": crop} if crop else {}
    deadline = time.monotonic() + max(0.0, timeout)
    clicks = 0
    while time.monotonic() < deadline:
        text, box = None, None
        for text in texts:
            box = auto.find_element(text, "ocr", threshold, **kwargs)
            if box:
                break
        if not box:
            time.sleep(interval)
            continue
        (x1, y1), (x2, y2) = box
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        # ★ 2026-12-16（实机 22:46 出现怪坐标 (1323,1165)；探针 23:37 同一路径却是正常 (363,474)，未复现）：
        #   **越界坐标不点** —— 框中心必须在 1920×1080 内；不在 ⇒ warning + 存一帧证据 + 返回 False
        #   （不猜、不点、不谎报成功）。
        if not (0 <= cx <= 1920 and 0 <= cy <= 1080):
            log.warning("点击坐标越界 (%d,%d)（文本=%r 框=%r）⇒ 拒绝点击、存帧留证", cx, cy, text, box)
            try:
                import cv2 as _cv2
                from pathlib import Path as _Path
                from sr_od.app.div_uni.m7a_port import runner as _R_bad
                _fr = _R_bad._frame_grab()
                if _fr is not None:
                    _dir = _Path(__file__).resolve().parents[5] / "debug" / "shots"
                    _dir.mkdir(parents=True, exist_ok=True)
                    _bp = _dir / ("entry_badbox_%s.jpg" % time.strftime("%H%M%S"))
                    _cv2.imwrite(str(_bp), _fr)
                    log.warning("越界坐标：已存帧 %s", _bp)
            except Exception as exc:                 # noqa: BLE001
                log.debug("越界存帧失败：%s", exc)
            return False
        clicks += 1
        log.info("点击「%s」@(%d,%d)（第 %d 次）", text, cx, cy, clicks)
        from sr_od.app.div_uni.m7a_compat import automation as _ai_lock
        with _ai_lock._INPUT_LOCK:       # ★ 2026-12-29（优化 3）：与主线程输入原语互斥
            if auto._input is not None and hasattr(auto._input, "click_standard"):
                auto._input.click_standard(cx, cy)
            else:
                auto.click_element_with_pos(((cx, cy), (cx, cy)))
        # ---- 点后复查 ----
        time.sleep(max(0.0, verify_wait))
        # ★ 2026-12-16（作者 A）：**预期下一个节点**优先 —— 「点了它之后该出现的东西」出现 = 成功，
        #   即使原文字还在别处（点「差分宇宙」成功后详情页标题也叫「差分宇宙」）。
        _next = NEXT_SEEN.get(key, ())
        if _next and any(_seen(_nk, timeout=0.0) for _nk in _next):
            log.info("点后复查：预期下一个节点已出现（%s 之一）⇒ 成功", "/".join(_next))
            return True
        still = None
        for _t in texts:
            still = auto.find_element(_t, "ocr", threshold, **kwargs)
            if still:
                break
        if not still:
            return True                      # 文字消失 ⇒ 页面动了 ✓
        scx = (still[0][0] + still[1][0]) // 2
        scy = (still[0][1] + still[1][1]) // 2
        if abs(scx - cx) > 24 or abs(scy - cy) > 24:
            log.info("点后复查：文字还在但框移了 (%d,%d)→(%d,%d) ⇒ 框漂，按新框再点",
                     cx, cy, scx, scy)
            if clicks >= max_clicks:
                log.warning("点后复查失败：点 %d 次「%s」框一直漂（最后 (%d,%d)）", clicks, text, scx, scy)
                return False
            continue                          # 下一轮重新找 = 用新框点
        log.info("点后复查：文字仍在原位 (%d,%d) ⇒ 这次点击没生效", cx, cy)
        if clicks >= max_clicks:
            log.warning("点后复查失败：点 %d 次「%s」界面没变（最后 (%d,%d)）", clicks, text, cx, cy)
            return False
    log.warning("在 %.1fs 内没找到文本 %s", timeout, texts)
    return False


def _click_std(x: int, y: int, settle: float = 1.6) -> None:
    """在标准坐标上点一下（用于图标类目标）。"""
    log.info("点击固定位置 (%d,%d)", x, y)
    from sr_od.app.div_uni.m7a_compat import automation as _ai_lock
    with _ai_lock._INPUT_LOCK:       # ★ 2026-12-29（优化 3）：与主线程输入原语互斥
        if auto._input is not None and hasattr(auto._input, "click_standard"):
            auto._input.click_standard(x, y)
        else:
            auto.click_element_with_pos(((x, y), (x, y)))
    time.sleep(settle)


def _seen(key: str, timeout: float = 1.2, interval: float = 0.6) -> bool:
    """``TEXTS[key]`` 是否在屏幕上（只看不点）。

    ★ 2026-11-23 00:12 实机：原版只查**一次**（timeout 参数没被用上），
      而 OCR 对动态光效文字会偶发读错（同一画面 00:11:53 能读、00:11:56 读不出），
      结果入口直接判"不在启动器画面"→ 白按 6 次 ESC → 放弃。
      改成在 timeout 内重试，偶发漏读不再致命。
    """
    texts, crop = TEXTS[key]
    kwargs = {"crop": crop} if crop else {}
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        for t in texts:
            if auto.find_element(t, "ocr", 0.85, **kwargs):
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


# ---------------------------------------------------------------------------
# 各阶段
# ---------------------------------------------------------------------------
def ensure_in_world(timeout: float = 90.0, max_absent: int = 3) -> bool:
    """确保已进入主世界（处理启动器画面的「点击进入」）。

    ★ 2026-11-22 实机踩到：游戏可能停在**别的界面**（例如上一次探针留下的指南页），
      此时既不是 main、也看不到「点击进入」。原来这里会死等 90 秒 ✗。
      现在连续 ``max_absent`` 次没看到「点击进入」就快速返回 False，
      交给调用方走「ESC → 指南」那条路。
    """
    deadline = time.monotonic() + max(0.0, timeout)
    absent = 0
    while time.monotonic() < deadline:
        if screen.current_screen() == "main":
            log.info("已在主世界")
            return True
        # 实机 00:13：这行字 OCR 偶发读错（动态光效），2.5 秒只够试一次
        # ⇒ 换成 15 秒，给它 4~6 次机会。点「点击进入」多等几秒完全不亏。
        if _click_text("click_enter", timeout=15.0):
            log.info("点了「点击进入」，等待主世界加载")
            for _ in range(60):
                time.sleep(1.0)
                if screen.current_screen() == "main":
                    log.info("已进入主世界")
                    return True
            absent = 0
            continue
        absent += 1
        if absent >= max_absent:
            log.info("连续 %d 次没看到「点击进入」⇒ 不在启动器画面，直接走菜单入口", absent)
            return False
        time.sleep(1.0)
    log.warning("未能确认进入主世界（当前 %s）", screen.current_screen())
    return False


def clear_settlement_pages(max_rounds: int = 8) -> bool:
    """把结算相关页面全部点掉（确认结算 / 返回主界面）。

    ★ 22:00 实机：这些页面出现时 ``is_in_run()`` 已经是 False，
      所以"先判断是否在局内再结算"的逻辑会直接返回、把页面留在屏幕上，
      之后所有步骤都在错界面空转。因此入口第一步**无条件**先清一遍。
    """
    handled_any = False
    for _ in range(max_rounds):
        if _seen("confirm_settle", timeout=1.5):
            log.info("清结算页：点「确认结算」")
            _click_text("confirm_settle", timeout=8.0)
            time.sleep(2.5)
            handled_any = True
            continue
        if _seen("return_main", timeout=1.5):
            log.info("清结算页：点「返回主界面」")
            _click_text("return_main", timeout=10.0)
            time.sleep(3.0)
            handled_any = True
            continue
        break
    return handled_any


def _open_pause_panel(tries: int = 3) -> bool:
    """确保局内暂停面板是**打开**状态并返回 True。

    ESC 是开关：面板已经开着时再按一次会把它关掉，然后我们去找「暂离/结束并结算」
    当然找不到（实机 00:37 就这么空转的）。所以必须先判再按。
    """
    for i in range(tries):
        if _seen("leave", timeout=1.2) or _seen("settle", timeout=1.2):
            return True
        log.info("打开暂停面板（ESC 第 %d 次）", i + 1)
        auto.press_key("esc")
        time.sleep(1.8)
    return _seen("leave", timeout=1.2) or _seen("settle", timeout=1.2)


def settle_current_run(timeout: float = 120.0) -> bool:
    """结束并结算当前这局，并把后续所有结算页面点完（回大厅/主世界）。

    实机 21:56~21:58 的完整链路：
      暂停面板 →「结束并结算」→「确认」→（星阶模式）「智瞳已完全熄灭…确认结算」
      →「返回主界面」→ 差分宇宙主界面。
    每一步都可能是不同按钮，所以这里做成**按钮驱动的循环**，而不是线性脚本。
    """
    if not screen.is_in_run():
        return True
    if not _open_pause_panel():
        log.warning("暂停面板打不开，无法结束并结算")
        return False
    if not _click_text("settle", timeout=8.0):
        log.warning("面板里没找到「结束并结算」")
        return False

    started = time.monotonic()
    clean = 0
    while time.monotonic() - started < timeout:
        handled = False
        if _seen("confirm_settle", timeout=1.5):
            log.info("点「确认结算」")
            _click_text("confirm_settle", timeout=8.0)
            time.sleep(2.5)
            handled = True
        elif _seen("return_main", timeout=1.5):
            log.info("点「返回主界面」")
            _click_text("return_main", timeout=10.0)
            time.sleep(3.0)
            handled = True
        elif _seen("confirm2", timeout=1.2):
            log.info("点「确认」")
            _click_text("confirm2", timeout=6.0)
            time.sleep(2.5)
            handled = True
        if handled:
            clean = 0
            continue
        if not screen.is_in_run():
            # ★ 2026-11-24 12:32 实机：只判"不在局内"会抓在中转帧上，
            #   紧接着暂停面板/HUD 回来又变回局内（随后入口一直说"在局内逃不出去"）。
            #   所以必须**界面也确认**已到主世界或差分宇宙大厅。
            cur = screen.current_screen()
            if cur in ("main", "divergent_main"):
                clean += 1
                if clean >= 2:
                    log.info("已结束并结算，界面=%r", cur)
                    return True
            else:
                clean = 0
                time.sleep(1.0)
        else:
            clean = 0
        time.sleep(1.5)
    log.warning("结束并结算超时（仍在局内=%r）", screen.is_in_run())
    return not screen.is_in_run()


def resume_to_mode_select(timeout: float = 90.0) -> bool:
    """把界面送到「能点继续进度」的那一屏（供移植代码自己续档）。

    ★★ 2026-11-22/23 实机两轮踩坑后重写，现在的原则是 **先看状态，再决定按键**：

    1. **已经在「继续进度」这一屏** → 直接成功（这是最常见的情况：
       ``process_re_enter`` 自己已经点过「暂离」并等到了主世界，我们再按 ESC 只会
       把暂停面板开开关关，然后报"找不到暂离" ⇒ ``RuntimeError: 未找到继续进度按钮``）。
    2. **在局内** → ESC 打开暂停面板（最多试 3 次，等面板出现）→ 点「暂离」
       （没有就「结束并结算」）→ 等回到主世界。
    3. **在大厅/主世界** → 只点「开始游戏」→（有「周期演算」就点）→ 停在继续进度那屏。
    4. 任何一步失败都返回 False，由调用方决定（不要假装成功）。
    """
    started = time.monotonic()

    def left() -> float:
        return max(0.0, timeout - (time.monotonic() - started))

    # ① 已经到"能点继续进度"的屏
    if _seen("continue", timeout=2.0):
        log.info("已在「继续进度」界面，无需导航")
        return True

    # ② 局内：ESC → 暂离
    if screen.is_in_run():
        log.info("局内：打开暂停面板并暂离")
        if not _open_pause_panel():
            log.warning("三次 ESC 都没等到暂停面板")
            return False

        if _seen("leave", timeout=1.0):
            _click_text("leave", timeout=5.0)
        elif _seen("settle", timeout=1.0):
            _click_text("settle", timeout=5.0)
            time.sleep(1.2)
            _click_text("confirm2", timeout=4.0)
        else:
            return False

        # 等真正离开局内（is_in_run 变假）
        for _ in range(int(min(30, left()))):
            if not screen.is_in_run():
                break
            time.sleep(1.0)
        log.info("暂离后局内=%r 界面=%r", screen.is_in_run(), screen.current_screen())

    # ③ 大厅/主世界：走到"继续进度"那屏
    if _seen("continue", timeout=2.0):
        return True

    if _seen("start", timeout=2.5):
        _click_text("start", timeout=6.0)
        time.sleep(2.0)
        if _seen("mode_cycle", timeout=2.0):
            _click_text("mode_cycle", timeout=4.0)
            time.sleep(1.5)
    elif not _seen("mode_cycle", timeout=2.0):
        log.info("既没有「开始游戏」也没有「周期演算」（当前 %r）", screen.current_screen())

    ok = _seen("continue", timeout=3.0)
    log.info("轻量返回到续档屏：%r（界面=%r）", ok, screen.current_screen())
    return ok


def leave_current_run(timeout: float = 90.0) -> bool:
    """退出当前这局（ESC → 结束并结算 → 确认），回到主世界/大厅。

    为什么单写一个：``_normalize_to_world`` 只按 ESC，在局内只会反复开合暂停面板，
    退不出去（暂停面板必须点「结束并结算」）。
    """
    if not screen.is_in_run():
        return True
    started = time.monotonic()
    if not _open_pause_panel():
        log.warning("暂停面板打不开")
        return False
    # ★ 23:01 实机：差分宇宙的暂停面板第一项是「暂离」（保留进度回大厅），
    #   「结束并结算」只在结算场景出现。所以**先试暂离**，别再一律找结束并结算。
    if _click_text("leave", timeout=6.0):
        log.info("已点「暂离」，等待回到大厅")
    elif _click_text("settle", timeout=6.0):
        log.info("已点「结束并结算」")
        time.sleep(1.2)
        _click_text("confirm2", timeout=5.0)
    else:
        log.warning("暂停面板里既没有「暂离」也没有「结束并结算」")
        return False
    time.sleep(2.5)
    while time.monotonic() - started < timeout:
        if not screen.is_in_run():
            log.info("已退出对局")
            return True
        time.sleep(2.0)
    log.warning("退出对局超时（仍在局内）")
    return False


def leave_to_world_via_zzz(timeout: float = 60.0) -> tuple[bool, str]:
    """差分宇宙 → 主世界（**表驱动唯一实现**，2026-12-07）。

    表在 ``m7a_port/ui_flow.py`` 的 ``EXIT``：
      in_run → ESC → pause → 点「暂离」 → world（保留进度）
      du_home / guide / menu / fenxiang → ESC → world
    **绝不点「结束并结算」**（会把这局结算掉）。

    ``BackToNormalWorldPlus.div_uni_in_run / div_uni_lobby`` 与
    ``tools/du_leave.py`` 都调这里，别再各写一套 ESC/点击。
    """
    from sr_od.app.div_uni.m7a_port import ui_flow as _flow

    return _flow.leave_to_world(max_steps=max(4, int(timeout / 3)))


def _normalize_to_world(max_esc: int = 6) -> bool:
    """连续 ESC 直到回到主世界（从详情页/局内可能要按 3~4 次）。

    ★ 实机教训：从「周期演算详情页」退回主世界要按 3~4 次 ESC，
      原来只试 3 次就放弃 → 永远打不开指南。
    """
    for i in range(max_esc):
        if _seen("return_main", timeout=1.5):
            log.info("检测到结算报告页 ⇒ 点「返回主界面」")
            _click_text("return_main", timeout=8.0)
            time.sleep(3.0)
            continue
        cur = screen.current_screen()
        # ★ 2026-12-15（作者）：被顶下线弹窗 —— OneDragon 的 current_screen() 认不出（返回 unknown），
        #   但我们的 `_screen_kind()` 认得出是 `kicked`。**不许再按 ESC**（只会一直按），
        #   交回恢复链（ensure_ready / navigate_to_mode_select 里的 ensure_in_run()）。
        try:
            from sr_od.app.div_uni.m7a_port import runner as _R_kn

            _kn = _R_kn._screen_kind()
        except Exception:                              # noqa: BLE001
            _kn = ""
        if _kn == "kicked":
            log.warning("入口：被顶下线弹窗（_screen_kind=kicked）⇒ 不按 ESC，交回恢复链")
            return False
        if cur == "main":
            return True
        if cur == "divergent_in_run":
            # ★ 局内按 ESC 只会开关暂停面板，永远退不回主世界（实机连按 6 次白费 2 分钟）。
            #   局内必须先走"暂离"，所以这里立刻返回 False 让调用方换策略。
            log.info("在局内 ⇒ ESC 退不出去，改为走暂离路径")
            return False
        log.info("ESC 退回主世界（第 %d 次，当前 %s）", i + 1, cur)
        auto.press_key("esc")
        time.sleep(1.5)
    return screen.current_screen() == "main"


def _open_guide() -> bool:
    """ESC 打开手机菜单 → 点「指南」。

    步骤：① 已经在菜单里就直接点；② 否则先规整回主世界；③ 再按一次 ESC 开菜单。
    """
    if _seen("guide", timeout=1.2):
        log.info("已在菜单里（能看到「指南」）")
        return _click_text("guide", timeout=8.0)

    if not _normalize_to_world():
        log.warning("没能退回主世界（当前 %s）", screen.current_screen())

    for i in range(3):
        auto.press_key("esc")
        time.sleep(1.7)
        if _seen("guide", timeout=1.2):
            log.info("菜单已打开（第 %d 次 ESC）", i + 1)
            break
    return _click_text("guide", timeout=8.0)


def _continue_from_home(timeout: float = 8.0) -> bool:
    """「继续进度」⇒ 点它并等回局内（状态机出边 du_home → 继续进度）。入口链共用这一份点击。

    ★ 2026-12-17（run26 20:47 实机）：模式选择页点「周期演算」卡后到的是 **du_home**（乐园漫记页，
      有「继续进度 / 结束并结算」）——按状态机出边走「继续进度」；两处（模式选择分支 / 快捷路径）
      共用这里，不新增裸 OCR 点击（闸门 ㉖ 棘轮）。
    """
    _click_text("continue", timeout=timeout)
    ok = screen.wait_for_screen_change("divergent_main", timeout=60)
    log.info("继续进度：%r（界面=%r）", ok, screen.current_screen())
    return ok or screen.is_in_run()


def navigate_to_mode_select(timeout: float = 180.0, *, enter_run: bool = True) -> bool:
    """把界面导航到「差分宇宙 - 模式选择」（或其子页/局内）。

    :param enter_run: 深度控制（实机关键）
        True  —— 一路点到「继续进度/启动」，最终进入局内（自己开跑时用）
        False —— 点到「开始游戏」后停下，停在"能看到继续进度"的那一屏。
                 这是 ``DivergentUniverse.change_to('divergent_mode_select')`` 的契约：
                 它随后会**自己**点「继续进度」（process_re_enter:918），
                 我们再点一次就点空了 ⇒ ``RuntimeError: 未找到继续进度按钮``。
    """
    started = time.monotonic()
    # ★ 第一步：无条件清理残留结算页（它们出现时 is_in_run 已是 False，不能靠它判断）
    clear_settlement_pages()

    # ★ 2026-12-15（作者）：**被顶下线 / 登录页 ⇒ 先走恢复链**（`_screen_kind` 认得出，
    #   OneDragon 的 `screen.current_screen()` 认不出 ⇒ 会滑到 ESC 路线）。
    try:
        from sr_od.app.div_uni.m7a_port import runner as _R_rec

        _k_ent = _R_rec._screen_kind()
    except Exception:                              # noqa: BLE001
        _k_ent = ""
    if _k_ent in ("kicked", "login"):
        log.info("入口：当前=%s ⇒ 走恢复链 ensure_in_run()（被顶下线/登录页）", _k_ent)
        _ok_ent, _det_ent = _R_rec.ensure_in_run(max_rounds=3, timeout=min(120.0, timeout))
        log.info("入口恢复链：ok=%s detail=%s", _ok_ent, _det_ent)
        if _ok_ent and enter_run:
            return True
        if _ok_ent:
            log.info("入口恢复链已回局内（enter_run=False）⇒ 继续原导航流程")

    # ★ 2026-12-30（作者：已知界面补进状态机）：已在差分宇宙「详情页」（周期演算/常规演算）
    #   ⇒ 直接点「启动「差分宇宙」/ 进入星阶模式」进局（旧代码 cur=unknown ⇒ 走 ESC→指南 绕圈/失败）
    if _k_ent == "du_detail":
        if not enter_run:
            log.info("已在差分宇宙详情页（du_detail）（enter_run=False）⇒ 不代点启动")
            return True
        if _seen("challenge", timeout=2.0):
            log.info("已在差分宇宙详情页（du_detail）⇒ 点「启动 / 进入星阶模式」")
            from sr_od.app.div_uni.m7a_port import ui_flow as _UF_dt

            _UF_dt._act(("text", "challenge"))   # 同一动作（闸门㉖：不在 entry 新增裸 OCR 点击）
            ok = screen.wait_for_screen_change("divergent_main", timeout=60)
            log.info("从详情页启动：%r（界面=%r）", ok, screen.current_screen())
            return ok or screen.is_in_run()

    def left() -> float:
        return max(0.0, timeout - (time.monotonic() - started))

    # ★ 局内判定用 is_in_run()（阶段图标/左上角文字），**不要**用 current_screen()：
    #   暂停面板打开时它会闪成 unknown，于是流程滑落到"ESC 找主世界"里空转
    #   （实机 23:02 连打 6 次 ESC 都没出来，因为局内 ESC 只开合暂停面板）。
    if screen.is_in_run():
        log.info("当前在局内 ⇒ 走「暂离」轻量路径回大厅/模式选择")
        if resume_to_mode_select():
            return True
        log.info("暂离路径失败，退回「结束并结算 + 指南」全流程")
        leave_current_run()

    cur = screen.current_screen()
    log.info("入口流程开始，当前界面：%s", cur)

    if cur in ("divergent_mode_select", "divergent_mode_select_normal", "divergent_mode_select_cycle"):
        if not enter_run:
            log.info("已在模式选择界面，跳过导航")
            return True
        # ★ 21:26 实机：enter_run=True 时不能在这里返回 —— 这里只是"模式选择"，
        #   还没进局；早期返回会让 ensure_ready 一直等不到局内、白重试 3 轮。
        log.info("已在模式选择界面 ⇒ 继续点进模式并启动")
        _click_std(*MODE_CARD_STD["cycle"], settle=2.5)
        if not _seen("challenge", timeout=2.5) and _seen("mode_normal", timeout=2.0):
            # 周期演算本周已完成 ⇒ 改走常规演算（拟合满级后是"进入星阶模式"）
            log.info("周期演算本周已完成 ⇒ 改走常规演算")
            _click_std(*MODE_CARD_STD["normal"], settle=2.5)
        # ★ 2026-12-17（run26 20:47 实机）：在模式选择页点「周期演算」卡后，到的是 **du_home**
        #   （乐园漫记页：有「继续进度 / 结束并结算」）——不是「启动「差分宇宙」」按钮。
        #   按状态机出边 du_home → 继续进度 → in_run 走；原来只认 challenge ⇒ 20:48:09
        #   「模式选择页没找到启动按钮」⇒ 入口白重试 4 分钟（20:48→20:54）。
        if _seen("continue", timeout=2.0):
            log.info("模式选择后到 du_home（继续进度）⇒ 按状态机出边点「继续进度」")
            return _continue_from_home(8.0)
        if _seen("challenge", timeout=3.0):
            _click_text("challenge", timeout=8.0)
            ok = screen.wait_for_screen_change("divergent_main", timeout=60)
            log.info("从模式选择直接启动：%r（界面=%r）", ok, screen.current_screen())
            return ok or screen.is_in_run()
        log.info("模式选择页没找到启动按钮（界面=%r）", screen.current_screen())
        return False

    # ★ 结算报告页（结束并结算之后）：先点「返回主界面」，否则后面全在错界面
    if _seen("return_main", timeout=1.5):
        log.info("检测到结算报告页 ⇒ 点「返回主界面」")
        _click_text("return_main", timeout=8.0)
        time.sleep(3.0)

    # ★ 快捷路径：如果已经在"周期演算详情页"（有「继续进度」按钮），点一下就直接进局，
    #   不用绕 指南→星球→差分宇宙→前往参与 那一整圈（实机约省 40 秒）。
    if _seen("continue", timeout=2.0):
        if not enter_run:
            # ★ enter_run=False 的契约：**停在**这一屏，继续进度由调用方自己点
            #   （DivergentUniverse.process_re_enter 会点）。我们点掉它会让对方点空。
            log.info("已在续档屏（enter_run=False ⇒ 不代点「继续进度」）")
            return True
        log.info("检测到「继续进度」⇒ 直接续档进局")
        if _continue_from_home(8.0):
            return True
        log.info("直接续档未成功，退回完整入口")

    # 只在「疑似启动器画面」时才做点击进入；其它界面（菜单/指南/详情页）直接走菜单入口
    if cur != "main":
        if _seen("click_enter", timeout=6.0):
            if not ensure_in_world(timeout=min(60.0, left())):
                return False
        else:
            log.info("当前不在启动器画面（%s）⇒ 直接走「ESC → 指南」入口", cur)

    # ① ESC → 指南
    if not _open_guide():
        log.warning("没能打开「指南」")
        return False
    time.sleep(1.5)

    # ② 指南顶部 → 星球页签（旷宇纷争）
    if not _seen("divergent", timeout=1.0):
        _click_std(GUIDE_PLANET_STD[0], GUIDE_PLANET_STD[1])
        time.sleep(1.5)

    # ③ 差分宇宙（先点左侧列表里的这一项，右侧才会切到它的详情）
    if not _click_text("divergent", timeout=10.0):
        log.warning("旷宇纷争页里没找到「差分宇宙」")
        return False
    time.sleep(1.5)

    # ④ 前往参与
    if not _click_text("participate", timeout=10.0):
        log.warning("详情页没找到「前往参与」")
        return False
    time.sleep(2.5)

    # ⑤ 主界面：继续进度优先；否则开始游戏 → 周期演算 → 继续/开始挑战
    if not _seen("continue", timeout=1.5):
        if _click_text("start", timeout=8.0):
            time.sleep(2.0)
        if _seen("mode_cycle", timeout=1.5):
            # ★ 固定坐标：_click_text 会把「周期演算」和「周期演算已完成」并框，点空（实测 y=604）
            _click_std(*MODE_CARD_STD["cycle"], settle=2.0)
        if not enter_run:
            # ★ 语义修正（实机 00:34）：enter_run=False 要做完 开始游戏→周期演算，
            #   只**不点**最后的「继续进度」—— 那时界面才真的出现这个按钮。
            ok = _seen("continue", timeout=4.0)
            log.info("入口流程（enter_run=False）停在续档屏：%r（界面=%r）", ok, screen.current_screen())
            return ok
        if _seen("continue", timeout=1.5):
            _click_text("continue", timeout=5.0)
        elif _seen("challenge", timeout=1.5):
            _click_text("challenge", timeout=5.0)
    else:
        _click_text("continue", timeout=5.0)

    # ⑥ 等待加载：点「启动」后游戏要 15~25 秒才进局（只会等 3 秒就判失败 ✗ 实机踩过）
    log.info("已点启动，等待进入局内（最多 90 秒）…")
    deadline = time.monotonic() + min(90.0, max(20.0, left()))
    cur = "unknown"
    while time.monotonic() < deadline:
        cur = screen.current_screen()
        if cur in ("divergent_in_run", "divergent_mode_select",
                   "divergent_mode_select_normal", "divergent_mode_select_cycle"):
            break
        time.sleep(2.0)

    ok = cur in ("divergent_in_run", "divergent_mode_select",
                 "divergent_mode_select_normal", "divergent_mode_select_cycle")
    log.info("入口流程结束：界面=%s 结果=%r 用时=%.0fs", cur, ok, time.monotonic() - started)
    return ok


def navigate_to_mode_select_mode(mode: str, timeout: float = 60.0) -> bool:
    """导航到模式选择的**子页**（常规/周期）。

    移植代码在 ``choose_level()`` 之前会 ``change_to("divergent_mode_select_cycle")``，
    那一步靠这里点对应卡片完成。
    """
    target = "divergent_mode_select_%s" % mode
    if screen.current_screen() == target:
        return True
    if not navigate_to_mode_select(timeout=timeout):
        return False
    if screen.current_screen() == target:
        return True

    key = MODE_TEXT.get(target)
    if key is None:
        return screen.wait_for_screen_change(target, timeout=10)
    if not _click_text(key, timeout=min(12.0, timeout)):
        log.warning("模式选择页没找到「%s」", TEXTS[key][0][0])
        return False
    return screen.wait_for_screen_change(target, timeout=min(20.0, timeout))


# ---------------------------------------------------------------------------
# 钩子
# ---------------------------------------------------------------------------
def install_entry_hook(enable: bool = True) -> None:
    """把本模块注册给 ``screen.change_to``。``enable=False`` 表示注销。"""
    if not enable:
        screen.set_entry_hook(None)
        log.info("入口钩子已注销")
        return

    def _hook(target: str) -> bool:
        inside = screen.is_in_run() or screen.current_screen() == "divergent_main"
        if target in MODE_TEXT:
            mode = "cycle" if target.endswith("cycle") else "normal"
            if inside and not resume_to_mode_select():
                return False
            if screen.current_screen() == target:
                return True
            return navigate_to_mode_select_mode(mode)
        if target.startswith("divergent_mode_select"):
            if inside:
                return resume_to_mode_select()
            return navigate_to_mode_select(enter_run=False)
        if target == "divergent_main":
            if inside:
                return True
            return navigate_to_mode_select(enter_run=False)
        log.warning("入口钩子不支持目标界面：%s", target)
        return False

    screen.set_entry_hook(_hook)
    log.info("入口钩子已注册（支持 divergent_main / mode_select / _normal / _cycle）")
