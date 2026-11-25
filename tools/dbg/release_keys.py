"""**释放所有可能被按住的按键**，并用 GetAsyncKeyState 做客观验证。

为什么需要单独一个工具（2026-11-26 作者提醒）
------------------------------------------------
自动化脚本里都有 ``try/finally`` + ``atexit`` 释放按键，但**强杀进程（Stop-Process -Force /
job_kill）不会执行 finally/atexit** ⇒ 按住的 W/A/S/D 会留在"按下"状态，角色自己一直走。

所以铁律：**任何取消后台任务之后，必须显式调用本工具**（一行命令）：

    python tools\\dbg\\release_keys.py

它会：
1. 把游戏窗口拉回前台（keyUp 只对前台窗口有效）；
2. 对 w/a/s/d/e/f/space/shift/tab/esc 逐个发 KEYUP（SendInput）；
3. 用 ``GetAsyncKeyState`` **复查**每个键的物理状态，打印"仍按住"的键（正常应为空）。

退出码 0 = 全部释放；1 = 有键仍为按下。
"""

from __future__ import annotations

import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

#: 需要关注/释放的键（名字 → 虚拟键码）
KEYS: dict[str, int] = {
    "w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44,
    "e": 0x45, "f": 0x46, "space": 0x20,
    "shift": 0x10, "tab": 0x09, "esc": 0x1B,
}


def _held_keys() -> list[str]:
    """``GetAsyncKeyState`` 高位为 1 表示当前处于按下状态。"""
    import ctypes

    user32 = ctypes.windll.user32
    held = []
    for name, vk in KEYS.items():
        if user32.GetAsyncKeyState(vk) & 0x8000:
            held.append(name)
    return held


def main() -> int:
    import ctypes
    import time as _t

    import win32con
    import win32gui

    user32 = ctypes.windll.user32

    # ---- ① 找游戏窗口并前置（keyUp 只对前台窗口有效）----
    wins: list[int] = []

    def _cb(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd) and "星穹铁道" in win32gui.GetWindowText(hwnd):
                wins.append(hwnd)
        except Exception:                    # noqa: BLE001
            pass

    win32gui.EnumWindows(_cb, None)
    if wins:
        try:
            win32gui.SetForegroundWindow(wins[0])
            _t.sleep(0.4)
            print(f"  游戏窗口已前置：{wins[0]}")
        except Exception as exc:             # noqa: BLE001
            print(f"  ⚠ 置前失败（继续尝试释放）：{exc}")
    else:
        print("  ⚠ 没找到游戏窗口，仍会发 KEYUP（对前台窗口生效）")

    before = _held_keys()
    print(f"  释放前仍处于按下状态的键：{before or '（无）'}")

    # ---- ② 逐个发 KEYUP ----
    for _name, vk in KEYS.items():
        user32.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
    # SendInput 兜底：有些游戏只认 SendInput 的扫码 keyup
    try:
        sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
        from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge

        b = bridge.current_input()
        if b is not None:
            b.release_all_keys("release_keys 工具")
            print("  已通过 one_dragon 输入后端 release_all_keys()")
    except Exception:                        # noqa: BLE001
        pass
    time.sleep(0.3)

    # ---- ③ 复查 ----
    after = _held_keys()
    if after:
        print(f"  ✗ 仍有键处于按下状态：{after}（再发一轮 KEYUP 并复查）")
        for _name, vk in KEYS.items():
            user32.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.4)
        after = _held_keys()
        if after:
            print(f"  ✗ 仍然按住：{after} —— 需要人工按一下该键或切出游戏窗口")
            return 1
    print("  ✓ 复查通过：所有方向键/功能键均为释放状态")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
