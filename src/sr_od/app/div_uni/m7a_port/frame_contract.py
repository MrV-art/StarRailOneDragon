# -*- coding: utf-8 -*-
"""帧契约（frame contract）—— **截图尺寸/颜色错误的机械防护**。

## 为什么需要这个文件

作者 2026-11-29：把截图尺寸和颜色搞错「犯过很多次了，要求有机制保证以后不再犯错」。
历史上真实踩过的坑（都能被本文件的检查挡住）：

| 症状 | 根因 |
|---|---|
| 只截到屏幕左上 1/4 | `get_window_region` 返回的是**标准帧坐标**(0,0,1920,1080)，被当成屏幕坐标交给 mss |
| 3840×2160 的窗口被报成 1920×1080 | 进程没有 per-monitor DPI 感知，Win32 给了**虚拟化**尺寸 |
| 树是黄的、截出来是蓝的 | mss 给 BGRA、PIL 给 RGB，回退路径混用后没转换 |
| 内容糊/偏 | 抓不到原生帧就**静默放大**到 3840，掩盖了上游错误 |

## 契约（任何取帧都必须满足）

1. **尺寸**：帧宽高 == 窗口**物理**客户区尺寸（由 `DwmGetWindowAttribute` 取，
   该 API 不受 DPI 虚拟化影响）；
2. **颜色**：mss 与 PIL 两条独立通道抓同一时刻的画面，转成同一顺序后**平均差 < 8**；
   通道弄反时这个值会 >40，直接暴露；
3. **不许静默放大**：尺寸不符就**报错**，让上游问题暴露，而不是 resize 糊过去。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

import numpy as np

#: 两条独立截图通道的平均像素差上限（同一时刻、同一区域）
COLOR_DIFF_MAX = 8.0


def enable_dpi_awareness() -> None:
    """声明 per-monitor DPI 感知（幂等，重复调用无害）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:                        # noqa: BLE001
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:                        # noqa: BLE001
        pass


def frame_rect(hwnd: int) -> tuple[int, int, int, int]:
    """窗口的**物理**屏幕矩形 ``(left, top, width, height)``。

    优先 `DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)` —— 它返回物理像素，
    不受 DPI 虚拟化影响；失败才回退 `GetWindowRect`。
    """
    enable_dpi_awareness()
    u = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi

    DWMWA_EXTENDED_FRAME_BOUNDS = 9

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    r = RECT()
    try:
        hr = dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                       ctypes.byref(r), ctypes.sizeof(r))
        if hr == 0 and (r.right - r.left) > 0 and (r.bottom - r.top) > 0:
            return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
    except Exception:                        # noqa: BLE001
        pass
    rr = RECT()
    u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rr))
    return int(rr.left), int(rr.top), int(rr.right - rr.left), int(rr.bottom - rr.top)


def grab_bgr(rect: tuple[int, int, int, int]) -> np.ndarray | None:
    """用 mss 抓一块区域，返回 **BGR** 数组（mss 原生是 BGRA）。"""
    left, top, width, height = rect
    if width <= 0 or height <= 0:
        return None
    try:
        import mss

        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
            arr = np.asarray(shot)           # BGRA
            if arr.ndim != 3 or arr.shape[2] < 3:
                return None
            return np.ascontiguousarray(arr[:, :, :3])   # BGR
    except Exception:                        # noqa: BLE001
        return None


def grab_rgb_via_pil(rect: tuple[int, int, int, int]) -> np.ndarray | None:
    """第二条独立通道：PIL ImageGrab 抓同一区域，返回 **RGB** 数组。"""
    try:
        from PIL import ImageGrab

        left, top, width, height = rect
        img = ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True)
        return np.asarray(img.convert("RGB"))
    except Exception:                        # noqa: BLE001
        return None


def cross_check_color(rect: tuple[int, int, int, int]) -> float | None:
    """两路截图转成同一顺序后的平均差；任一通道失败返回 None。

    **通道弄反时该值会 >40**，正常应 <8。
    """
    a = grab_bgr(rect)                       # BGR
    b = grab_rgb_via_pil(rect)               # RGB
    if a is None or b is None:
        return None
    if a.shape != b.shape:
        return None
    a_bgr = a.astype(np.int16)
    b_bgr = b[:, :, ::-1].astype(np.int16)   # RGB → BGR
    return float(np.abs(a_bgr - b_bgr).mean())


def assert_frame(frame: np.ndarray | None, rect: tuple[int, int, int, int],
                 tag: str = "frame") -> np.ndarray:
    """校验帧符合契约；不符就**抛异常**（绝不静默放大）。"""
    if frame is None:
        raise RuntimeError(f"{tag}: 帧为空")
    _l, _t, w, h = rect
    fh, fw = frame.shape[:2]
    if (fw, fh) != (w, h):
        raise RuntimeError(
            f"{tag}: 尺寸 {fw}x{fh} != 窗口物理尺寸 {w}x{h}"
            "（常见根因：DPI 虚拟化 / 抓错区域 / 静默放大，禁止 resize 掩盖）"
        )
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise RuntimeError(f"{tag}: 通道数 {frame.shape} 不是 3 通道 BGR")
    return frame
