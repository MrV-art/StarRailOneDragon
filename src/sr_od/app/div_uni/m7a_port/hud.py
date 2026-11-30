# -*- coding: utf-8 -*-
"""**状态 HUD**：把"我现在在干什么"实时显示在屏幕上，且**不进截图**。

作者 2026-11-30 要求：
  1. 「在做什么的日志直接打印到屏幕上」—— 不用盯控制台；
  2. 「这个图层不能影响截图和 OCR」—— 它必须对 `mss`/BitBlt/DXGI **不可见**。

实现要点（为什么能同时满足）：
  · 一个置顶小窗，右上角，半透明；
  · 调 `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE=0x11)`
    ⇒ **屏幕截图 API 抓不到它**（Windows 10 2004+），但人眼能看到。
  · 因此 OCR 看到的仍是纯净的游戏画面。

用法（runner 内部调用，无需手动管理）：
    from sr_od.app.div_uni.m7a_port import hud
    hud.set("pause", "点暂离", "坐标 (0.703, 0.831)")
开关：环境变量 `SR_OD_HUD=0` 可关闭（默认开）。
"""

from __future__ import annotations

import os
import queue
import threading
import time

_WDA_EXCLUDEFROMCAPTURE = 0x00000011

_q: "queue.Queue[tuple[str, str, str]]" = queue.Queue(maxsize=64)
_started = False
_lock = threading.Lock()

#: 最近若干条（给日志/控制台复用，也方便回放比对）
_history: list[tuple[float, str, str, str]] = []


def enabled() -> bool:
    return os.getenv("SR_OD_HUD", "1") != "0"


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
    root.geometry("620x150+%d+%d" % (
        max(0, root.winfo_screenwidth() - 640), 24))
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.82)
    root.configure(bg="#101010")
    lab_state = tk.Label(root, text="idle", font=("Consolas", 17, "bold"),
                         fg="#33ff99", bg="#101010", anchor="w", justify="left")
    lab_state.pack(fill="x", padx=8, pady=(6, 0))
    lab_act = tk.Label(root, text="", font=("Consolas", 13),
                       fg="#ffd24d", bg="#101010", anchor="w", justify="left")
    lab_act.pack(fill="x", padx=8)
    lab_hist = tk.Label(root, text="", font=("Consolas", 10),
                        fg="#9fb3c8", bg="#101010", anchor="w", justify="left")
    lab_hist.pack(fill="both", expand=True, padx=8, pady=(0, 6))

    # ★ 关键：让这个窗口**不进入屏幕捕获**（mss/BitBlt/DXGI 都抓不到）
    #   实测（2026-11-30）：必须设置在**顶层父窗口**上，且要等窗口真正建好：
    #     child : SetWindowDisplayAffinity 返回 False（无效）
    #     parent: 返回 True，之后 mss 截图里确实看不到这个窗口
    def _exclude_from_capture() -> bool:
        try:
            import ctypes

            u = ctypes.windll.user32
            root.update_idletasks()
            root.update()
            for attempt in range(6):
                child = root.winfo_id()
                parent = u.GetParent(child) if child else 0
                for hwnd in (parent, child):
                    if not hwnd:
                        continue
                    if u.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), _WDA_EXCLUDEFROMCAPTURE):
                        cur = ctypes.c_ulong(0)
                        u.GetWindowDisplayAffinity(ctypes.c_void_p(hwnd), ctypes.byref(cur))
                        if cur.value == _WDA_EXCLUDEFROMCAPTURE:
                            return True
                time.sleep(0.15)
        except Exception:                    # noqa: BLE001
            return False
        return False

    if not _exclude_from_capture():
        # 兜底：抓不到"排除"就把窗口挪到**第二块屏**（游戏在 0 号屏，截图只抓游戏窗口）
        try:
            sw = root.winfo_screenwidth()
            root.geometry("620x150+%d+%d" % (sw + 40, 24))
            root.update()
        except Exception:                    # noqa: BLE001
            pass

    lines: list[str] = []

    def pump() -> None:
        try:
            while True:
                state, action, detail = _q.get_nowait()
                lab_state.config(text=state)
                lab_act.config(text=action)
                if detail:
                    lines.append(time.strftime("%H:%M:%S") + "  " + detail)
                    del lines[:-5]
                    lab_hist.config(text="\n".join(lines[-5:]))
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
