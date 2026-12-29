"""ASU（Auto_Simulated_Universe）移植包的底层 IO 接口。

为什么单独一个模块
------------------
ASU 原码直接调 ``win32api.mouse_event`` / ``pyautogui`` / 自己的 BitBlt 截屏。
这三样在本机都不能用：

* ``mouse_event`` 是**旧 API**，崩铁会吞掉大部分事件（本项目实测：十次九次没效果）
  ⇒ 必须换 ``SendInput``；
* ``pyautogui.screenshot`` 慢（~200ms/帧），且拿的是**物理像素**；
* ASU 的 ``Screen`` 用 BitBlt + ``win32print.GetDeviceCaps`` 算真实分辨率 —— 我们是
  4K 屏、一步到位由 OneDragon 归一化到 1920×1080，不需要也不该走它那条路。

所以这里只暴露 ASU 用到的四个原语，实现全部换成我们**已验证**的那套。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

#: 一次相对移动的最大像素（避免单次 dx 过大被系统截断）
MAX_STEP = 400


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_void_p)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort),
                ("wParamH", ctypes.c_ushort)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUTUNION)]


INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


def _send(*inputs: _INPUT) -> None:
    n = len(inputs)
    arr = (_INPUT * n)(*inputs)
    ctypes.windll.user32.SendInput(n, arr, ctypes.sizeof(_INPUT))


def _input_locked(fn):
    """★ 2026-12-29（优化 3）：整函数持有全局输入锁 automation._INPUT_LOCK（RLock）。"""
    from functools import wraps

    @wraps(fn)
    def _w(*a, **k):
        from sr_od.app.div_uni.m7a_compat import automation as _ai
        with _ai._INPUT_LOCK:
            return fn(*a, **k)

    return _w


@_input_locked
def rel_move(dx: int, dy: int) -> None:
    """**相对**移动鼠标（= ASU 里 ``win32api.mouse_event(MOUSEEVENTF_MOVE, dx, dy)`` 的替代）。

    ★ 崩铁会吞 ``mouse_event``，只认 ``SendInput``。分步发送，单步 ≤ MAX_STEP。
    """
    dx = int(dx)
    dy = int(dy)
    if dx == 0 and dy == 0:
        return
    steps = max(1, (max(abs(dx), abs(dy)) + MAX_STEP - 1) // MAX_STEP)
    sx, sy = int(round(dx / steps)), int(round(dy / steps))
    for i in range(steps):
        mx = sx if i < steps - 1 else dx - sx * (steps - 1)
        my = sy if i < steps - 1 else dy - sy * (steps - 1)
        item = _INPUT(type=INPUT_MOUSE)
        item.union.mi = _MOUSEINPUT(dx=mx, dy=my, mouseData=0,
                                    dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=None)
        _send(item)
    _notify_action()


#: 虚拟键码（只列 ASU 用到的）
VK = {"w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44, "f": 0x46, "e": 0x45,
      "m": 0x4D, "v": 0x56, "r": 0x52, "q": 0x51, "space": 0x20,
      "shift": 0x10, "esc": 0x1B, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34}
#: 当前按下的键（供收尾统一释放）
_down: set[str] = set()


@_input_locked
def key_down(key: str) -> None:
    """按下（= ASU ``keyops.keyDown`` 的替代）。"""
    vk = VK.get(key)
    if vk is None:
        return
    item = _INPUT(type=INPUT_KEYBOARD)
    item.union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=None)
    _send(item)
    _down.add(key)
    _notify_action()


@_input_locked
def key_up(key: str) -> None:
    vk = VK.get(key)
    if vk is None:
        return
    item = _INPUT(type=INPUT_KEYBOARD)
    item.union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)
    _send(item)
    _down.discard(key)
    _notify_action()


def release_all() -> list[str]:
    """释放所有仍按下的键（收尾必须调，避免"人自己在走"）。"""
    left = sorted(_down)
    for k in left:
        key_up(k)
    return left


@_input_locked
def click() -> None:
    """在当前光标处左键单击（= ASU ``pyautogui.click()`` 的替代）。

    ★ 2026-12-22（作者实机：平A/点击偶尔被吞）：原来走 ``mouse_event``（按下→0.02s→抬起）。
      仓库结论是**星铁会吞 mouse_event 合成的点击** ⇒ 与 rel_move 一样改 SendInput：
      按下 → 0.05s → 抬起。
    """
    down = _INPUT(type=INPUT_MOUSE)
    down.union.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN,
                                time=0, dwExtraInfo=None)
    up = _INPUT(type=INPUT_MOUSE)
    up.union.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP,
                              time=0, dwExtraInfo=None)
    _send(down)
    time.sleep(0.05)
    _send(up)
    _notify_action()


def capture_bgr():
    """抓一帧（1920×1080，BGR，OpenCV 友好），与 AsuScreen.grab 一致。"""
    from sr_od.app.div_uni.m7a_compat import auto

    import cv2
    import numpy as np

    auto.take_screenshot()
    shot = auto.screenshot
    if shot is None:
        return None
    arr = np.asarray(shot)
    if arr.ndim == 3 and arr.shape[2] == 4:
        arr = arr[:, :, :3]
    if arr.shape[0] != 1080 or arr.shape[1] != 1920:
        arr = cv2.resize(arr, (1920, 1080), interpolation=cv2.INTER_AREA)
    # PIL RGB → BGR（ASU 全链路按 BGR 处理）
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def capture_pil():
    """同 ``capture_bgr`` 但返回 PIL.Image（ASU 有地方要 PIL）。"""
    from PIL import Image

    bgr = capture_bgr()
    if bgr is None:
        return None
    return Image.fromarray(bgr[:, :, ::-1])


def window_rect() -> tuple[int, int, int, int]:
    """游戏窗口客户区屏幕矩形（物理像素，已声明 DPI 感知）。"""
    import win32gui

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:                        # noqa: BLE001
        pass
    hits: list[int] = []

    def _cb(h, _):
        try:
            if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                hits.append(h)
        except Exception:                    # noqa: BLE001
            pass

    win32gui.EnumWindows(_cb, None)
    if not hits:
        return (0, 0, 1920, 1080)
    hwnd = hits[0]
    l, t, r, b = win32gui.GetClientRect(hwnd)
    sx, sy = win32gui.ClientToScreen(hwnd, (l, t))
    ex, ey = win32gui.ClientToScreen(hwnd, (r, b))
    return (sx, sy, ex, ey)


def _notify_action() -> None:
    """★ 2026-12-16（作者「统一」）：任何输入动作后通知 P1 观测快照作废。

    asud 的原语（mouse_event / SendInput）也得挂到同一个钩子（`automation._ACTION_HOOKS`）——
    否则一步内动作完，下一步同帧读到的还是动作之前的缓存帧
    （2026-12-16 选择页 BLOCKED_NO_SELECTION 的根因就是这类漏挂）。
    """
    try:
        from sr_od.app.div_uni.m7a_compat import automation as _auto

        _auto._notify_action()
    except Exception:                      # noqa: BLE001
        pass
