# -*- coding: utf-8 -*-
"""G3：**唯一抓帧来源**（FrameProvider）。

2026-12-16 作者：「先把工程这套屎山处理好」——路线图 G3。
G3 之前有 4 条抓图路径，各自实现「找窗口 → 取 DWM 物理矩形 → 抓帧 → 校验」，
坐标空间还不一致（4K 事故的根）：

| 路径 | 给谁 |
|---|---|
| `runner._frame_grab()`（frame_contract，mss 原生 4K）| 我们自己的判据 |
| `Screenshot.capture_native()`（m7a_compat，mss + PIL 兜底）| `auto.screenshot` 用（缩到 1920）|
| `Screenshot.take_screenshot()` / `auto.take_screenshot()` | OneDragon 的 M7A 判据 |
| `tools/dbg/shot.py` | 诊断 |

本模块是**唯一的原生抓帧实现**；其它路径只能是它的视图：
  · `runner._frame_grab()` / `shot.grab_4k()`  → `grab4k()`           （4K 原生）
  · `auto.screenshot` / `shot.grab_1080()`     → `to_std(grab4k())`   （1920×1080，INTER_AREA）

纪律（与 runner._frame_grab 一致，不要改坏）：
  · 用 DwmGetWindowAttribute 取**物理**矩形（`frame_contract.frame_rect`）；
  · 结果过 `frame_contract.assert_frame`：尺寸不符**直接报错**，绝不 resize 糊过去；
  · 每进程首次做一次 mss vs PIL 双通道颜色交叉校验（差 >8 告警）；
  · 任何失败返回 None 并记日志。
"""
from __future__ import annotations

try:                                    # 统一走 compat 的 log（与其它模块同一条日志）
    from sr_od.app.div_uni.m7a_compat.log import log  # type: ignore[no-redef]
except Exception:                       # noqa: BLE001
    import logging as _logging

    log = _logging.getLogger("sr_od.frame_source")

#: 每进程只做一次双通道颜色交叉校验
_COLOR_CHECKED = False


def game_hwnd() -> int:
    """取**真正的**游戏窗口句柄（同标题会返回 5 个窗口 ⇒ 按客户区面积最大挑）。

    ★ 2026-11-29 16:5x 实测：同标题出现 5 个窗口（同一 pid）——
        hwnd=123538034  3840x2160   ← 真正渲染的那个
        hwnd=2822474      131x36    ← 鬼窗口（像标题条）
        hwnd=983334/20709660/33686912  0x0 ← 鬼窗口
      旧实现取第一个匹配 ⇒ 前台被抢到**鬼窗口**上，游戏收不到任何输入。
    现在按**客户区面积最大**挑。
    """
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _l):
        try:
            n = u.GetWindowTextLengthW(hwnd)
            if not n:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if "星穹铁道" not in buf.value:
                return True
            if not u.IsWindowVisible(hwnd):
                return True
            r = wintypes.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(r))
            w, h = r.right - r.left, r.bottom - r.top
            if w >= 640 and h >= 360:
                found.append((w * h, hwnd))
        except Exception:                    # noqa: BLE001
            pass
        return True

    u.EnumWindows(_cb, 0)
    if not found:
        return 0
    found.sort(reverse=True)
    return found[0][1]


# ★ 2026-12-29（优化 5，作者「做」）：**抓帧短缓存（TTL 0.2s）+ 动作后作废** ——
#   m7a auto 的类判据（每轮 4~5 次 find_element/click_element → 帧提供者 grab4k → to_std）
#   在同一画面上一连抓 4~5 次 4K（每轮 panels 段 ~0.63s，实测）。缓存后同一瞬间的连击共用一帧；
#   任何输入动作（_obs_invalidate）会 invalidate() 清掉（⇒ 点完看到的一定是新帧）。
_CACHE = {"t": 0.0, "hwnd": 0, "frame": None}
_CACHE_TTL = 0.2


def invalidate() -> None:
    """动作后作废抓帧缓存（runner._obs_invalidate 会调）。"""
    _CACHE["frame"] = None
    _CACHE["t"] = 0.0


def grab4k(hwnd: int | None = None):
    """抓一帧**原生窗口分辨率** BGR（4K 屏 = 3840×2160）。

    契约：`frame_contract.assert_frame`（尺寸不符直接报错）＋首次双通道颜色校验。
    任何失败返回 None 并记日志，**绝不 resize**。
    """
    from sr_od.app.div_uni.m7a_port import frame_contract as FC

    try:
        import time as _time

        if hwnd is None:
            hwnd = game_hwnd()
        if not hwnd:
            return None
        if (_CACHE["frame"] is not None and _CACHE["hwnd"] == hwnd
                and (_time.monotonic() - _CACHE["t"]) < _CACHE_TTL):
            return _CACHE["frame"]
        rect = FC.frame_rect(hwnd)
        frame = FC.grab_bgr(rect)
        if frame is None:
            log.warning("抓帧失败：mss 返回空（rect=%s）", rect)
            return None
        FC.assert_frame(frame, rect, tag="frame_grab")

        global _COLOR_CHECKED
        if not _COLOR_CHECKED:
            _COLOR_CHECKED = True
            d = FC.cross_check_color(rect)
            if d is None:
                log.warning("帧颜色交叉校验不可用（PIL/mss 有一路失败）")
            elif d > FC.COLOR_DIFF_MAX:
                log.error("帧颜色异常：mss 与 PIL 平均差 %.1f（上限 %.0f）⇒ 疑似通道顺序错误",
                          d, FC.COLOR_DIFF_MAX)
            else:
                log.info("帧契约通过：%dx%d，双通道颜色差 %.1f", frame.shape[1], frame.shape[0], d)
        _CACHE["frame"] = frame
        _CACHE["hwnd"] = hwnd
        _CACHE["t"] = _time.monotonic()
        return frame
    except Exception as exc:                 # noqa: BLE001
        log.warning("抓帧异常：%s: %s", type(exc).__name__, exc)
        return None


def to_std(bgr, size: tuple[int, int] = (1920, 1080)):
    """把帧缩到 OneDragon 标准 1920×1080（INTER_AREA）—— 坐标空间是 1920 的那套判据用。"""
    if bgr is None:
        return None
    import cv2

    h, w = bgr.shape[:2]
    if (w, h) == tuple(size):
        return bgr
    return cv2.resize(bgr, tuple(size), interpolation=cv2.INTER_AREA)


__all__ = ["game_hwnd", "grab4k", "to_std", "invalidate"]
