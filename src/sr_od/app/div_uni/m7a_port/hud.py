# -*- coding: utf-8 -*-
"""**状态 HUD**：把"我现在在干什么"实时显示在屏幕上，且**不影响识别**。

作者 2026-11-30 要求：
  1. 「在做什么的日志直接打印到屏幕上」—— 不用盯控制台；
  2. 「这个图层不能影响截图和 OCR」。

⚠️ 第一版做法（`WDA_EXCLUDEFROMCAPTURE` 让窗口对截图不可见）**在远程画面下失效**：
   作者用 UU 远程，远程的视频通道等价于"屏幕捕获" ⇒ 窗口被排除 ⇒ **他根本看不见**。

✅ 现在改成"**画进画面、但识别时抹掉**"：
   · HUD 窗口贴在**游戏窗口底部中间**（远程能看到）；
   · `hud.mask_rect(bgr)` 把这同一块区域涂黑，**只作用于我们做识别的那份帧**；
   · 因此：人眼/远程能看到 HUD，而 OCR、模板匹配、门检测看到的永远是"没有 HUD"的画面。

布局（全部用比例，随分辨率自适应）：
   x ∈ [0.30, 0.70]，y ∈ [0.915, 0.995]      —— 压在画面底部，避开阶段行/小地图/技能栏

开关：**默认关闭**；`SR_OD_HUD=1` 可打开。关闭时 `set()` 零成本、`mask_rect()` 原样返回。
"""

from __future__ import annotations

import os
import queue
import threading
import time

#: HUD 窗口占据的画面比例（左上 x, 左上 y, 宽, 高）—— 与 `_worker()` 的 geometry 必须一致
# ★ 2026-11-30：从「底部中间」挪到「底部左侧」—— 原来的区间与 RESET_CROP_PAUSE_WIDE
#   (0.55~0.97, 0.65~0.95) 有 0.55~0.70 × 0.915~0.95 的重叠，会把「结束并结算」遮掉。
HUD_RECT = (0.015, 0.895, 0.315, 0.100)
#: 识别时被涂黑的区域 = HUD 绘制区域（两者必须**始终相同**，tests/test_hud_mask.py 会查）
MASK_RATIO = HUD_RECT

_q: "queue.Queue[tuple[str, str, str]]" = queue.Queue(maxsize=64)
_started = False
_lock = threading.Lock()

#: 最近若干条（给日志/控制台复用，也方便回放比对）
_history: list[tuple[float, str, str, str]] = []


def enabled() -> bool:
    """HUD 默认**关闭**（作者 2026-11-30 裁定 A）。

    原因：屏幕 HUD 每次脚本一跑就弹个小窗（左下角），脚本退出又消失，
    既打扰操作又逼着 `mask_rect()` 涂黑左下角一块识别区域。
    现在状态信息统一走**手机状态卡**（/divuni/state，甲/乙/丙），屏幕 HUD 不再需要。
    想临时打开：`SR_OD_HUD=1`。
    """
    return os.getenv("SR_OD_HUD", "0") == "1"


def mask_rect(bgr):
    """把 HUD 那块区域涂黑（**只用于识别用的帧副本**）。返回同一帧。"""
    if bgr is None or not enabled():
        return bgr
    try:
        h, w = bgr.shape[:2]
        x1 = int(HUD_RECT[0] * w)
        y1 = int(HUD_RECT[1] * h)
        x2 = int((HUD_RECT[0] + HUD_RECT[2]) * w)
        y2 = int((HUD_RECT[1] + HUD_RECT[3]) * h)
        bgr[max(0, y1):min(h, y2), max(0, x1):min(w, x2)] = 0
    except Exception:                        # noqa: BLE001
        pass
    return bgr


def _game_rect() -> tuple[int, int]:
    """游戏窗口左上角（HUD 贴到它底部中间）。取不到就用主屏左上。"""
    try:
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _cb(hwnd, _lp):
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if "星穹铁道" not in buf.value:
                return True
            r = wintypes.RECT()
            u.GetClientRect(hwnd, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            if area > 0:
                found.append((area, hwnd))
            return True

        u.EnumWindows(_cb, 0)
        if not found:
            return (0, 0)
        found.sort(reverse=True)
        hwnd = found[0][1]
        pt = wintypes.POINT(0, 0)
        u.ClientToScreen(hwnd, ctypes.byref(pt))
        return (pt.x, pt.y)
    except Exception:                        # noqa: BLE001
        return (0, 0)


def _worker() -> None:
    try:
        import tkinter as tk
    except Exception:                        # noqa: BLE001
        return
    try:
        root = tk.Tk()
    except Exception:                        # noqa: BLE001
        return
    root.title("M7A 状态")
    root.overrideredirect(True)               # 无标题栏，更像"游戏内浮层"
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.88)
    root.configure(bg="#101010")
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    gw, gh = sw, sh
    try:
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        gw, gh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except Exception:                        # noqa: BLE001
        pass
    bx, by = _game_rect()
    w = max(560, int(HUD_RECT[2] * gw))
    h = max(120, int(HUD_RECT[3] * gh))
    x = bx + int(HUD_RECT[0] * gw)
    y = by + int(HUD_RECT[1] * gh)
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    lab_state = tk.Label(root, text="idle", font=("Consolas", 18, "bold"),
                         fg="#33ff99", bg="#101010", anchor="w", justify="left")
    lab_state.pack(fill="x", padx=10, pady=(4, 0))
    lab_act = tk.Label(root, text="", font=("Consolas", 14),
                       fg="#ffd24d", bg="#101010", anchor="w", justify="left")
    lab_act.pack(fill="x", padx=10)
    lab_hist = tk.Label(root, text="", font=("Consolas", 10),
                        fg="#9fb3c8", bg="#101010", anchor="w", justify="left")
    lab_hist.pack(fill="both", expand=True, padx=10, pady=(0, 4))

    lines: list[str] = []

    def pump() -> None:
        try:
            while True:
                state, action, detail = _q.get_nowait()
                lab_state.config(text=state)
                lab_act.config(text=action)
                if detail:
                    lines.append(time.strftime("%H:%M:%S") + "  " + detail)
                    del lines[:-3]
                    lab_hist.config(text="\n".join(lines[-3:]))
        except queue.Empty:
            pass
        root.after(120, pump)

    pump()
    root.mainloop()


def set(state: str, action: str = "", detail: str = "") -> None:
    """更新 HUD（关闭时是零成本：一个环境变量判断）。"""
    _history.append((time.time(), state, action, detail))
    if len(_history) > 400:
        del _history[:-400]
    if not enabled():
        return
    global _started
    if not _started:
        with _lock:
            if not _started:
                _started = True
                threading.Thread(target=_worker, name="hud", daemon=True).start()
                time.sleep(0.35)                 # 等窗口建好，避免前几条丢
    try:
        _q.put_nowait((state, action, detail))
    except queue.Full:
        pass


def recent(n: int = 8) -> list[tuple[float, str, str, str]]:
    return _history[-n:]
