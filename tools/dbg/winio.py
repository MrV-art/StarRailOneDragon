"""可靠的 Windows 输入原语（抄 dsh-computer-use 的经验，2026-11-27 17:1x）。

为什么不用现成的 `auto.click_element_with_pos` / `auto.drag_mouse`
------------------------------------------------------------------
它们是"发完即忘"：`SendInput` 一返回就当成功。但 dsh-computer-use 的源码注释写得很清楚
（`backend/parts/06-related-capture.ps1`，作者踩过）：

1. **指针不会在 SendInput 返回时立刻到位** —— 必须轮询 `GetCursorPos` 直到真的到达目标；
2. **`SetCursorPos` 是"瞬移"，应用可能忽略甚至撤销**；真正可靠的是 SendInput 的
   `MOUSEEVENTF_MOVE`（我们转视角那件事也是同样的结论）；
3. **`SendInput` 只报告"插入了几个事件"**，部分成功 ≠ 成功；还要**用 GetCursorPos 验证
   光标真的动了**，否则说明输入被系统/目标丢弃（锁屏、更高完整性级别、非控制台会话）。

本模块只做三件事：`move_to` / `click` / `drag` / `wheel`，全部带"到位校验"。
所有坐标都是**窗口内 0~1 比例**（与 M7A 的 1920x1080 约定一致，也与游戏 4K 窗口无关）。

用例::

    from winio import WinIO

    io = WinIO(hwnd)
    io.click(0.13, 0.33)                 # 先移动、等到位、再按下抬起
    io.drag(0.16, 0.70, 0.16, 0.45)      # 分步拖拽，结束时校验位移
    io.wheel(0.16, 0.45, -3)             # 滚轮（-3 = 向上滚 3 格）
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

# ---------------------------------------------------------------- Win32 常量/结构
_MOVE = 0x0001
_DOWN = 0x0002
_UP = 0x0004
_WHEEL = 0x0800
_ABS = 0x8000


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mi", _MOUSEINPUT)]


class WinIO:
    """窗口内 0~1 比例的鼠标原语（带到位校验）。"""

    def __init__(self, hwnd: int, settle_ms: int = 12):
        self.hwnd = int(hwnd)
        self.user32 = ctypes.windll.user32
        self._settle = max(0, int(settle_ms)) / 1000.0

    # ------------------------------------------------------------ 基础
    def rect(self) -> tuple[int, int, int, int]:
        import win32gui

        return win32gui.GetWindowRect(self.hwnd)

    def size(self) -> tuple[int, int]:
        l, t, r, b = self.rect()
        return max(1, r - l), max(1, b - t)

    def cursor(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def cursor_frac(self) -> tuple[float, float]:
        px, py = self.cursor()
        l, t, _r, _b = self.rect()
        w, h = self.size()
        return ((px - l) / w, (py - t) / h)

    def focus(self, tries: int = 3) -> bool:
        """把窗口提到前台（输入只发送给前台窗口）。"""
        import win32gui

        for _ in range(max(1, tries)):
            if win32gui.GetForegroundWindow() == self.hwnd:
                return True
            try:
                win32gui.SetForegroundWindow(self.hwnd)
            except Exception:                # noqa: BLE001
                pass
            time.sleep(0.15)
        return win32gui.GetForegroundWindow() == self.hwnd

    # ------------------------------------------------------------ 事件发送
    def _send(self, dx: int, dy: int, data: int, flags: int) -> int:
        inp = _INPUT(type=0, mi=_MOUSEINPUT(dx, dy, data, flags, 0, None))
        return int(self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))

    def move_to(self, fx: float, fy: float, timeout_ms: int = 400,
                tol_px: int = 4) -> bool:
        """移动光标到窗口内比例位置，并**轮询确认真的到位**。

        返回 True = 到位；False = SendInput 之后光标没到（输入被丢弃的典型症状）。
        """
        target_px = self._to_screen(fx, fy)
        cur = self.cursor()
        dist = abs(target_px[0] - cur[0]) + abs(target_px[1] - cur[1])
        # 绝对坐标用 0..65535 全屏网格（与窗口无关）
        sx, sy = self._to_absolute(target_px[0], target_px[1])
        if dist <= tol_px:
            return True
        self._send(sx, sy, 0, _MOVE | _ABS)
        deadline = time.time() + max(0.05, timeout_ms / 1000.0)
        while time.time() < deadline:
            cur = self.cursor()
            if abs(target_px[0] - cur[0]) <= tol_px and abs(target_px[1] - cur[1]) <= tol_px:
                return True
            # 绝对移动在大距离下偶有偏差 ⇒ 用相对增量补齐（也是 dsh-computer-use 的做法）
            dx = target_px[0] - cur[0]
            dy = target_px[1] - cur[1]
            if abs(dx) > tol_px or abs(dy) > tol_px:
                self._send(dx, dy, 0, _MOVE)
            time.sleep(self._settle)
        return False

    def click(self, fx: float, fy: float, hold_ms: int = 40) -> bool:
        """移动到位后单击。返回 False 表示"移动没到位"或"按下/抬起没送到"。"""
        self.focus()
        if not self.move_to(fx, fy):
            return False
        time.sleep(self._settle)
        n1 = self._send(0, 0, 0, _DOWN)
        time.sleep(max(0.01, hold_ms / 1000.0))
        n2 = self._send(0, 0, 0, _UP)
        return n1 == 1 and n2 == 1

    def drag(self, fx: float, fy1: float, fy2: float, steps: int = 12,
             hold_ms: int = 30) -> bool:
        """在固定 x 上从 fy1 拖到 fy2（比例），分步移动并**校验终点**。"""
        self.focus()
        if not self.move_to(fx, fy1):
            return False
        time.sleep(self._settle)
        if self._send(0, 0, 0, _DOWN) != 1:
            return False
        ok = True
        try:
            for i in range(1, max(2, steps) + 1):
                t = i / float(max(2, steps))
                y = fy1 + (fy2 - fy1) * t
                target_px = self._to_screen(fx, y)
                cur = self.cursor()
                dx, dy = target_px[0] - cur[0], target_px[1] - cur[1]
                if dx or dy:
                    self._send(dx, dy, 0, _MOVE)
                time.sleep(self._settle)
        finally:
            self._send(0, 0, 0, _UP)
        time.sleep(0.08)
        end_px = self._to_screen(fx, fy2)
        cur = self.cursor()
        if abs(cur[1] - end_px[1]) > 12:
            ok = False
        return ok

    def wheel(self, fx: float, fy: float, notches: int) -> bool:
        """把光标放到 (fx,fy) 后滚轮（notches<0 向上、>0 向下；每格 120）。

        dsh-computer-use 提醒：一次塞太多事件会被拒绝，所以**分块**发。
        """
        self.focus()
        if not self.move_to(fx, fy):
            return False
        step = 1 if notches > 0 else -1
        sent = 0
        for _ in range(abs(notches)):
            data = int((120 * step) & 0xFFFFFFFF)
            if self._send(0, 0, data, _WHEEL) == 1:
                sent += 1
            time.sleep(0.03)
        return sent == abs(notches)

    # ------------------------------------------------------------ 坐标换算
    def _to_screen(self, fx: float, fy: float) -> tuple[int, int]:
        l, t, _r, _b = self.rect()
        w, h = self.size()
        return (int(l + max(0.0, min(1.0, fx)) * w),
                int(t + max(0.0, min(1.0, fy)) * h))

    @staticmethod
    def _to_absolute(px: int, py: int) -> tuple[int, int]:
        import win32api

        sw = win32api.GetSystemMetrics(0) or 1
        sh = win32api.GetSystemMetrics(1) or 1
        return (int(px * 65535 / max(1, sw - 1)), int(py * 65535 / max(1, sh - 1)))
