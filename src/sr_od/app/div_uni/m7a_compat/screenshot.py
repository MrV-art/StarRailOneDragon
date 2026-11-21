"""``Screenshot``：真实现（本地窗口截图），不是桩。

只实现移植代码用到的三件事：

* ``Screenshot.get_window(title)`` —— 按窗口标题找游戏窗口；
* ``Screenshot.get_window_region(window)`` —— 返回 ``(left, top, width, height)``；
* ``Screenshot.take_screenshot(title, crop=...)`` —— 截图并返回
  ``(PIL.Image, screenshot_pos, screenshot_scale_factor)``。

``take_screenshot`` 的第三个返回值恒为 ``1.0``：我们不做 M7A 那种
「宽 > 1920 时缩到 1920」的重采样（会把尺度对齐搞复杂）。如果宿主自己
截了帧，可以用 ``set_frame_provider()`` 把帧喂进来，避免重复截图：

    Screenshot.set_frame_provider(lambda title, crop: (pil_img, pos, 1.0))

帧提供者的返回值与 ``take_screenshot`` 完全一致；返回 ``None`` 表示本帧无效。

注意（尺度对齐相关）
--------------------
这里返回的 ``screenshot_pos`` 是 **被裁剪区域**在屏幕上的
``(left, top, width, height)``。``auto`` 之所以还需要「整帧宽度」，
是因为模板是按原始 UI 宽度截的 —— 见 ``automation.py`` 的尺度扫描注释。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from .log import log


def _require_pil():
    try:
        from PIL import Image, ImageGrab  # noqa: F401
    except ImportError as exc:  # pragma: no cover - Pillow 是 pyautogui 的依赖
        raise RuntimeError("截图需要 Pillow：请先安装 Pillow / pyautogui") from exc


class Window:
    """游戏窗口的最小描述（够 get_window_region 用即可）。"""

    __slots__ = ("title", "hwnd", "left", "top", "width", "height")

    def __init__(self, title: str, hwnd: int, left: int, top: int, width: int, height: int):
        self.title = title
        self.hwnd = hwnd
        self.left = left
        self.top = top
        self.width = width
        self.height = height

    def __repr__(self) -> str:
        return f"Window({self.title!r}, hwnd={self.hwnd}, {self.left},{self.top} {self.width}x{self.height})"


class Screenshot:
    """本地窗口截图（Windows / win32）。"""

    #: 可选的帧提供者（我们自己的截图管线可以接管，签名见模块 docstring）
    _frame_provider: Optional[Callable] = None

    #: 最近一次截图时「未裁剪窗口」的 (宽, 高)。
    #: ``auto`` 的尺度扫描要用整帧宽度（模板是按整窗宽截的），
    #: 从裁剪后宽度反推会因取整误差放大（小 crop 下能差 2%），所以在这里留一份。
    last_full_size: Optional[tuple[int, int]] = None

    # -- 帧提供者 -----------------------------------------------------
    @classmethod
    def set_frame_provider(cls, provider: Optional[Callable]) -> None:
        """注册/清除外部帧提供者。传 ``None`` 恢复真实截图。"""
        cls._frame_provider = provider

    # -- 窗口 ---------------------------------------------------------
    @staticmethod
    def get_window(title):
        """按标题精确查找顶层窗口；找不到返回 ``False``（与 M7A 一致）。"""
        try:
            import win32gui
        except ImportError:
            log.warning("未安装 pywin32，无法按窗口标题定位游戏窗口")
            return False

        found = []

        def _enum(hwnd, _):
            # 注意：回调**绝不能返回 False**（pywin32 会把「提前终止」当成
            # EnumWindows 失败并抛 error(0/5, 'EnumWindows', ...)），
            # 也不能让异常穿出去。这里只收集，最后统一判断。
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                if win32gui.GetWindowText(hwnd) == title:
                    found.append(hwnd)
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_enum, None)
        except Exception as exc:
            log.error("枚举窗口失败：%s", exc)
            return False

        if not found:
            return False

        hwnd = found[0]
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            # 尽量用客户区（去掉标题栏/边框），游戏一般是无边框全屏，两者一致
            try:
                client = win32gui.GetClientRect(hwnd)
                origin = win32gui.ClientToScreen(hwnd, (0, 0))
                left, top = origin
                right, bottom = origin[0] + client[2], origin[1] + client[3]
            except Exception:
                pass
            return Window(title, hwnd, int(left), int(top),
                          int(right - left), int(bottom - top))
        except Exception as exc:
            log.error("读取窗口区域失败：%s", exc)
            return False

    @staticmethod
    def get_window_region(window):
        """返回 ``(left, top, width, height)``；窗口无效时**明确报错**。"""
        if not window:
            raise RuntimeError(
                "未找到游戏窗口（Screenshot.get_window 返回 False）；"
                "请先确认游戏正在运行，或用 auto._set_screenshot_for_test() 注入帧"
            )
        return int(window.left), int(window.top), int(window.width), int(window.height)

    @staticmethod
    def get_window_real_resolution(window):
        """窗口客户区真实分辨率。当前实现与 ``get_window_region`` 同源。"""
        left, top, width, height = Screenshot.get_window_region(window)
        return width, height

    @staticmethod
    def is_application_fullscreen(window) -> bool:
        try:
            left, top, width, height = Screenshot.get_window_region(window)
            import ctypes
            user32 = ctypes.windll.user32
            return (width, height) == (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        except Exception:
            return False

    # -- 截图 ---------------------------------------------------------
    @staticmethod
    def capture_screen_with_mss(region):
        """用 mss 截一块屏幕区域（更快；没装 mss 时由调用方回退 ImageGrab）。"""
        import mss
        from PIL import Image

        with mss.mss() as sct:
            shot = sct.grab(region)
            return Image.frombytes("RGB", shot.size, shot.rgb)

    @staticmethod
    def take_screenshot(title, crop=(0, 0, 1, 1), use_background_screenshot=None,
                        prefer_frame_screenshot=True, require_background=None):
        """截取游戏窗口。

        :param crop: ``(x, y, w, h)`` 相对比例，注意是**宽高**不是右下角坐标。
        :return: ``(PIL.Image, (left, top, w, h), 1.0)``；失败返回 ``False``。
        """
        provider = Screenshot._frame_provider
        if provider is not None:
            try:
                result = provider(title, crop)
                if result:
                    return result
                log.warning("帧提供者返回空帧")
                return False
            except Exception as exc:
                log.error("帧提供者异常：%s", exc)
                return False

        _require_pil()

        window = Screenshot.get_window(title)
        if not window:
            return False

        left, top, width, height = Screenshot.get_window_region(window)
        if width <= 0 or height <= 0:
            return False

        crop_left = int(left + width * crop[0])
        crop_top = int(top + height * crop[1])
        crop_width = int(width * crop[2])
        crop_height = int(height * crop[3])
        if crop_width <= 0 or crop_height <= 0:
            log.error("裁剪区域无效：crop=%s window=%sx%s", crop, width, height)
            return False

        region = {"left": crop_left, "top": crop_top,
                  "width": crop_width, "height": crop_height}

        image = None
        try:
            image = Screenshot.capture_screen_with_mss(region)
        except ImportError:
            image = None
        except Exception as exc:
            log.debug("mss 截图失败，回退 ImageGrab：%s", exc)

        if image is None:
            try:
                from PIL import ImageGrab
                image = ImageGrab.grab(
                    bbox=(crop_left, crop_top, crop_left + crop_width, crop_top + crop_height),
                    all_screens=True,
                )
            except Exception as exc:
                log.error("截图失败：%s", exc)
                return False

        if image.mode != "RGB":
            image = image.convert("RGB")

        Screenshot.last_full_size = (width, height)
        screenshot_pos = (crop_left, crop_top, crop_width, crop_height)
        return image, screenshot_pos, 1.0


__all__ = ["Screenshot", "Window"]
