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

# 标准帧尺寸：帧提供者（OneDragon 的 controller.get_screenshot）已经把任何分辨率
# 归一化成这个尺寸，所以**检测框、模板、OCR 全部工作在标准帧坐标系**。
# 上游一部分逻辑用「窗口几何」推算屏幕中心，必须让它拿到的也是标准帧坐标系，
# 否则 4K 下中心会被算成 1920（真实是 960）——见 get_window_region 的说明。
STD_FRAME_WIDTH = 1920
STD_FRAME_HEIGHT = 1080

# 让本进程 DPI 感知：否则 200% 缩放下 GetClientRect 返回**逻辑**像素
# （3840x2160 的窗口报成 1920x1080），真实分辨率与全屏判断都会失真。
try:                                    # pragma: no cover - 仅 Windows
    import ctypes as _ctypes
    _ctypes.windll.user32.SetProcessDPIAware()
except Exception:                       # noqa: BLE001
    pass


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


_MULTI_WIN_LOGGED = False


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

        # ★ 2026-11-29 16:5x 实测：同标题会出现**多个窗口**（当时 4 个：
        #   2822474 / 123538034 / 983334 / 20709660，都是一个 pid 的 Unity 窗口）。
        #   旧代码取 found[0]，正好取到一个取不到画面的"鬼窗口" ⇒ take_screenshot
        #   报「未找到游戏窗口」。现在按**客户区面积最大**挑真正那个。
        best = None
        for hwnd in found:
            try:
                if win32gui.IsIconic(hwnd):
                    continue
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                try:
                    client = win32gui.GetClientRect(hwnd)
                    origin = win32gui.ClientToScreen(hwnd, (0, 0))
                    left, top = origin
                    right, bottom = origin[0] + client[2], origin[1] + client[3]
                except Exception:
                    pass
                w, h = int(right - left), int(bottom - top)
                if w < 320 or h < 200:          # 鬼窗口/零尺寸，跳过
                    continue
                area = w * h
                if best is None or area > best[0]:
                    best = (area, hwnd, left, top, w, h)
            except Exception:
                continue
        if best is None:
            log.warning("标题匹配到 %d 个窗口，但没有可用尺寸的（全部过小或最小化）", len(found))
            return False
        _area, hwnd, left, top, w, h = best
        if len(found) > 1:
            # 只在**首次**打印（每帧截图都打会刷屏，实测把日志刷成几千行、还拖慢）
            global _MULTI_WIN_LOGGED
            if not _MULTI_WIN_LOGGED:
                _MULTI_WIN_LOGGED = True
                log.info("同标题窗口 %d 个 ⇒ 选客户区最大的 hwnd=%s (%dx%d)", len(found), hwnd, w, h)
        return Window(title, hwnd, int(left), int(top), int(w), int(h))

    @staticmethod
    def get_window_region(window):
        """返回 ``(left, top, width, height)``；窗口无效时**明确报错**。

        ★★ 2026-11-24 22:47 实机定案：这里**必须返回「标准帧」坐标系** ``(0, 0, 1920, 1080)``，
           而不是真实窗口尺寸。

        为什么：本仓库的帧来自 OneDragon 的 ``controller.get_screenshot()``，它**已经把
        3840x2160 归一化成 1920x1080 标准帧**，所以模板匹配、YOLO 框、OCR 框**全部是
        标准帧坐标**。而上游有一批代码用窗口几何做"屏幕中心"：
        ``screen_center_x = win_x + width // 2``（``process_event_stage`` /
        ``process_random_door``）。4K 下 ``width=3840`` ⇒ 中心被算成 **1920**，
        而真实中心是 960 ⇒ ``offset = 框中心 - 1920`` 永远是大负数
        ⇒ 事件区一直按 A 横移、永远靠不近 ⇒ 被判"有可破坏物遮挡"、无限攻击直到超时。
        （实测 22:35 异常区就是这么卡死的；M7A 在 13:19 是 1.7 秒就走到事件并看到 F 提示。）

        返回标准帧坐标系后，上游所有几何计算与检测框统一，4K/1080p 下行为一致。
        真实客户区尺寸仍可用 ``get_window_real_resolution`` 取（日志/诊断用）。
        """
        if not window:
            raise RuntimeError(
                "未找到游戏窗口（Screenshot.get_window 返回 False）；"
                "请先确认游戏正在运行，或用 auto._set_screenshot_for_test() 注入帧"
            )
        return 0, 0, STD_FRAME_WIDTH, STD_FRAME_HEIGHT

    @staticmethod
    def get_window_real_resolution(window):
        """**真实**客户区分辨率（仅诊断/日志用；坐标换算请用 ``get_window_region``）。"""
        if not window:
            raise RuntimeError("未找到游戏窗口")
        return int(window.width), int(window.height)

    @staticmethod
    def is_application_fullscreen(window) -> bool:
        try:
            width, height = Screenshot.get_window_real_resolution(window)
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
    def _make_dpi_aware():
        """声明 per-monitor DPI 感知 —— 否则 Win32/mss 都会被虚拟化。

        ★ 2026-11-29 16:5x 实测：不声明时 3840×2160 的窗口被报成 1920×1080，
          mss 只截到**屏幕左上四分之一**，于是所有"画面对不上/转视角无效"都是假的。
        """
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    @staticmethod
    def capture_native(title):
        """**按原生分辨率**截整窗（4K 就返回 3840×2160），作者 2026-11-29 要求不再归一化。

        返回 ``(np.ndarray BGR, (w, h))`` 或 ``None``。
        """
        import numpy as np

        Screenshot._make_dpi_aware()
        window = Screenshot.get_window(title)
        if not window:
            return None
        left, top, width, height = int(window.left), int(window.top), int(window.width), int(window.height)
        if width <= 0 or height <= 0:
            return None
        region = {"left": left, "top": top, "width": width, "height": height}
        img = None
        try:
            import mss

            with mss.mss() as sct:
                shot = sct.grab(region)
                arr = np.asarray(shot)          # BGRA
                img = arr[:, :, :3].copy()      # BGR
        except Exception:
            img = None
        if img is None:
            try:
                from PIL import ImageGrab

                pil = ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True)
                img = np.asarray(pil.convert("RGB"))[:, :, ::-1].copy()
            except Exception:
                return None
        return img, (width, height)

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

        # ★ 2026-11-29 16:2x 实测：`get_window_region` 返回的是**标准帧坐标** (0,0,1920,1080)，
        #   旧代码把它当**屏幕坐标**交给 mss ⇒ 截到的是 4K 屏幕的左上角 1920×1080，
        #   内容错位（阶段行 OCR 读到 '崩坏：星穹铁道'、门检测全废）。
        #   正确做法：先按真实窗口抓原生帧，再缩放到 1920×1080 再裁。
        native = Screenshot.capture_native(title)
        if native is not None:
            img0, (nw, nh) = native
            if (nw, nh) != (1920, 1080):
                import cv2

                img0 = cv2.resize(img0, (1920, 1080), interpolation=cv2.INTER_AREA)
            left, top, width, height = 0, 0, 1920, 1080
        else:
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

        if native is not None:
            # ★ 2026-12-15（作者 4K 问题）：**原来这里把 img0 丢掉了** ——
            #   后面无条件 `capture_screen_with_mss(region)`，而 region 是
            #   (0, 0, 1920, 1080) ↓
            #   = **4K 屏幕的左上 1/4**（不是缩放到 1080 的整帧）。
            #   实测：auto.screenshot(1920×1080) 与 4K 帧左上 1/4 的平均差 0.25、
            #   与真正下采样的平均差 82 ⇒ 4K 上 OCR 读不到「点击空白处关闭」、判成战斗。
            #   正确做法：直接裁 img0（已按 INTER_AREA 缩到 1920×1080）。
            import numpy as np
            from PIL import Image

            sub = img0[crop_top:crop_top + crop_height, crop_left:crop_left + crop_width]
            image = Image.fromarray(np.ascontiguousarray(sub[:, :, ::-1]))
            Screenshot.last_full_size = (width, height)
            screenshot_pos = (crop_left, crop_top, crop_width, crop_height)
            return image, screenshot_pos, 1.0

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
