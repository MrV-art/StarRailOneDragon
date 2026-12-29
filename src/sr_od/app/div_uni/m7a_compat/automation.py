"""``auto``：M7A 自动化对象的核心适配实现。

接口签名**逐字对齐** M7A ``module/automation/automation.py``（v2026.11.19），
默认值也照抄源码，方便日后直接 diff。已实现的部分：

* ``find_element`` 全部分支：image / image_threshold / text(ocr) / hsv /
  yolo / yolo_with_multiple_targets / image_with_multiple_targets /
  image_count / crop / min_distance_text；未知类型抛 ``NotImplementedError``。
* 截图（``take_screenshot``）、OCR（``perform_ocr`` / ``get_single_line_text``）、
  输入（click / press_key / press_mouse / drag_mouse）、``fill_crop_with_color``。

三条关键实现说明（都是踩过的坑，别随手改）：

1. **模板匹配必须做尺度对齐**：M7A 的模板是按约 1880 宽的 UI 截的，
   我们 1600 宽截图要缩到 ~0.85 才能匹配上。见 ``_scale_candidates``。
2. **缩放参考宽度是「整帧宽度」而不是「裁剪后宽度」**：
   业务代码经常 ``crop=(33/1920, 52/1080, 68/1920, 60/1080)`` 只截左上角
   一小块（1600 宽下只有 57px），拿裁剪宽度算缩放会得到 0.03 这种荒唐值。
   所以 ``take_screenshot`` 会额外记住整帧宽度 ``_frame_full_width``。
3. **YOLO 完全照 M7A 的 letterbox**：灰 114 填充、BGR→RGB、CHW、/255，
   输出 ``1x300x6`` 每行 ``x1,y1,x2,y2,score,cls``，坐标除以 scale 还原。
   优先 DML，失败自动回 CPU。

输入层
------
使用 ``SendInput``（不是 ``mouse_event``）：星铁会吞掉 ``mouse_event`` 合成的
点击（仓库内 ``workbench/游戏自动化-转视角与输入注入.md`` 已实测记录）。
键盘走**扫描码**（``KEYEVENTF_SCANCODE``），游戏读扫描码更稳。
所有按下的键都会记在 ``_held_keys`` 里，``release_all_keys()`` / ``atexit``
会兜底释放 —— 强杀进程导致 W 键卡住、角色自己一直往前走，是本仓库
明令禁止再犯的事故。
"""

from __future__ import annotations

import atexit
import ctypes
import math
import os
import threading
import time
from ctypes import wintypes as wt

import cv2
import numpy as np
from PIL import Image

from . import paths
from .config import cfg
from .log import log
from .screenshot import Screenshot

# ---------------------------------------------------------------------------
# Win32 SendInput 封装
# ---------------------------------------------------------------------------
_ULONG_PTR = ctypes.c_size_t

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008

_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_MAPVK_VK_TO_VSC = 0


# ---------------------------------------------------------------- 动作钩子（2026-12-15）
# 给 runner 的观测快照（P1）用：auto 的**输入类**方法一被调用，就通知"画面变了"
# （清掉缓存的帧/OCR）。只读方法（ocr / screenshot / find_element）不触发。
_ACTION_HOOKS: list = []

# ★ 2026-12-29（优化 3，作者）：**全局输入锁（RLock）** —— 同一时刻只允许一条输入路径动光标/按键。
#   并发来源：ensure_ready 的 _entry_worker 后台线程（entry._click_text/_click_std → OneDragon controller）、
#   主线程 _click_reset_button → _send_click_norm、asud 的 3 个线程（rel_move/click/key_down/key_up）。
#   用 RLock（同线程可重入）—— 输入原语之间互调不会死锁。
_INPUT_LOCK = threading.RLock()


def input_locked(fn):
    """装饰器：整函数持有全局输入锁 `_INPUT_LOCK`（RLock，同线程可重入）。"""
    from functools import wraps

    @wraps(fn)
    def _w(*a, **k):
        with _INPUT_LOCK:
            return fn(*a, **k)

    return _w


def _notify_action() -> None:
    for _cb in list(_ACTION_HOOKS):
        try:
            _cb()
        except Exception:          # noqa: BLE001
            pass


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


#: 键名 -> 虚拟键码。字母/数字走 ``ord()``，不在这里列。
_VK_MAP = {
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "spacebar": 0x20, "tab": 0x09,
    "enter": 0x0D, "return": 0x0D, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
    "alt": 0x12, "lalt": 0xA4, "ralt": 0xA5,
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
    "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
}

#: 这些键必须带 EXTENDEDKEY，否则会被当成小键盘/左侧键
_EXTENDED_KEYS = {0x26, 0x28, 0x25, 0x27, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x90, 0xA3, 0xA5, 0x5C}


def _key_to_vk(key: str) -> int:
    """把 M7A/pyautogui 风格键名转成虚拟键码。"""
    name = str(key).strip()
    lower = name.lower()
    if lower in _VK_MAP:
        return _VK_MAP[lower]
    if len(name) == 1:
        char = name.upper()
        if "A" <= char <= "Z" or "0" <= char <= "9":
            return ord(char)
        if lower in _VK_MAP:
            return _VK_MAP[lower]
    if lower.startswith("f") and lower[1:].isdigit():
        number = int(lower[1:])
        if 1 <= number <= 24:
            return 0x70 + number - 1
    raise ValueError(f"不认识的按键名：{key!r}（如需扩展请加到 automation._VK_MAP）")


class _InputSender:
    """SendInput 的薄封装（键盘扫描码 + 绝对坐标鼠标）。"""

    def __init__(self):
        self._available = True
        try:
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        except Exception as exc:  # 非 Windows（如 CI/单测跑在 Linux）时降级为 no-op
            log.warning("SendInput 不可用，输入类调用将返回 False：%s", exc)
            self._available = False
            self._user32 = None
            self._held_keys = {}
            self._mouse_down = False
            return
        # 明确声明 argtypes，64 位下否则会截断结构体指针
        self._user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wt.UINT
        self._user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
        self._user32.MapVirtualKeyW.restype = wt.UINT
        self._held_keys: dict[str, int] = {}
        self._mouse_down = False

    # -- 底层 ---------------------------------------------------------
    def _send(self, *inputs: _INPUT) -> bool:
        if not self._available:
            return False
        count = len(inputs)
        array = (_INPUT * count)(*inputs)
        sent = self._user32.SendInput(count, array, ctypes.sizeof(_INPUT))
        if sent != count:
            log.warning("SendInput 只发出 %s/%s 个事件（错误码 %s）",
                        sent, count, ctypes.get_last_error())
            return False
        return True

    @staticmethod
    def _key_input(vk: int, up: bool) -> _INPUT:
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC)
        flags = _KEYEVENTF_SCANCODE
        if vk in _EXTENDED_KEYS:
            flags |= _KEYEVENTF_EXTENDEDKEY
        if up:
            flags |= _KEYEVENTF_KEYUP
        item = _INPUT(type=_INPUT_KEYBOARD)
        item.u.ki = _KEYBDINPUT(wVk=0, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _virtual_desk(self):
        user32 = self._user32
        return (user32.GetSystemMetrics(_SM_XVIRTUALSCREEN),
                user32.GetSystemMetrics(_SM_YVIRTUALSCREEN),
                max(1, user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)),
                max(1, user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)))

    def _mouse_input(self, flags: int, x: int = 0, y: int = 0) -> _INPUT:
        item = _INPUT(type=_INPUT_MOUSE)
        item.u.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flags,
                                time=0, dwExtraInfo=0)
        if flags & _MOUSEEVENTF_MOVE:
            vx, vy, vw, vh = self._virtual_desk()
            # 绝对坐标：把物理像素映射到 0..65535（虚拟桌面）
            item.u.mi.dx = int(round((x - vx) * 65535 / max(1, vw - 1)))
            item.u.mi.dy = int(round((y - vy) * 65535 / max(1, vh - 1)))
        return item

    # -- 键盘 ---------------------------------------------------------
    def key_down(self, key: str) -> bool:
        if not self._available:
            return False
        try:
            vk = _key_to_vk(key)
        except ValueError as exc:
            log.error("%s", exc)
            return False
        if self._send(self._key_input(vk, up=False)):
            self._held_keys[str(key).lower()] = vk
            return True
        return False

    def key_up(self, key: str) -> bool:
        if not self._available:
            return False
        name = str(key).lower()
        vk = self._held_keys.pop(name, None)
        if vk is None:
            try:
                vk = _key_to_vk(key)
            except ValueError as exc:
                log.error("%s", exc)
                return False
        return self._send(self._key_input(vk, up=True))

    def release_all_keys(self, why: str = "") -> None:
        if not self._available:
            return
        for vk in list(self._held_keys.values()):
            self._send(self._key_input(vk, up=True))
        if self._held_keys:
            log.warning("已释放残留按键：%s（%s）",
                        ", ".join(self._held_keys), why or "兜底")
        self._held_keys.clear()
        if self._mouse_down:
            self._send(self._mouse_input(_MOUSEEVENTF_LEFTUP))
            self._mouse_down = False
            log.warning("已释放残留的鼠标左键（%s）", why or "兜底")

    # -- 鼠标 ---------------------------------------------------------
    def mouse_move(self, x: int, y: int) -> bool:
        if not self._available:
            return False
        return self._send(self._mouse_input(_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE
                                            | _MOUSEEVENTF_VIRTUALDESK, int(x), int(y)))

    def mouse_down(self, x=None, y=None) -> bool:
        if not self._available:
            return False
        if x is not None and y is not None and not self.mouse_move(x, y):
            return False
        if not self._send(self._mouse_input(_MOUSEEVENTF_LEFTDOWN)):
            return False
        self._mouse_down = True
        return True

    def mouse_up(self) -> bool:
        if not self._available:
            return False
        self._mouse_down = False
        return self._send(self._mouse_input(_MOUSEEVENTF_LEFTUP))


# ---------------------------------------------------------------------------
# OCR（接仓库自带的 onnxocr / ppocrv5，不下载任何模型）
# ---------------------------------------------------------------------------
class _OcrEngine:
    """懒加载的 OCR 引擎：``<repo>/src/onnxocr`` + ``assets/models/onnx_ocr/ppocrv5``。

    第一次调用才初始化（约 0.3~0.8s），失败原因会缓存在 ``last_error``，
    后续调用直接返回空列表并写一次 error 日志 —— 不重试、不假装成功。
    """

    _MODEL_DIR = paths.REPO_ROOT / "assets" / "models" / "onnx_ocr" / "ppocrv5"

    def __init__(self):
        self._engine = None
        self.last_error: str | None = None
        self._logged = False
        self.init_ms: float | None = None

    @property
    def model_dir(self):
        return self._MODEL_DIR

    def _load(self):
        error = self._probe()
        if error:
            self.last_error = error
            return
        started = time.perf_counter()
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr

        model_dir = str(self._MODEL_DIR)
        self._engine = ONNXPaddleOcr(
            use_angle_cls=False,
            use_gpu=False,
            det_model_dir=os.path.join(model_dir, "det.onnx"),
            rec_model_dir=os.path.join(model_dir, "rec.onnx"),
            cls_model_dir=os.path.join(model_dir, "cls.onnx"),
            rec_char_dict_path=os.path.join(model_dir, "ppocrv5_dict.txt"),
            vis_font_path=os.path.join(model_dir, "simfang.ttf"),
        )
        self.init_ms = (time.perf_counter() - started) * 1000
        log.info("OCR 引擎已就绪（onnxocr/ppocrv5，初始化 %.0f ms）", self.init_ms)

    def _probe(self) -> str | None:
        """检查依赖与模型是否齐备，返回缺口描述（None 表示可用）。"""
        paths.ensure_src_on_path()
        try:
            import onnxocr  # noqa: F401
        except Exception as exc:
            return f"无法导入仓库内 onnxocr（{exc}）；确认 <repo>/src 在 sys.path 上"
        missing = [name for name in ("det.onnx", "rec.onnx", "ppocrv5_dict.txt")
                   if not (self._MODEL_DIR / name).exists()]
        if missing:
            return f"OCR 模型缺失：{', '.join(missing)}（期望目录 {self._MODEL_DIR}）"
        return None

    #: 送进 OCR 的图，**短边/行高**小于这个值就先放大。
    #: ★ 2026-12-10 根因：截图管线把所有帧归一化到 1920×1080（screenshot.py:306），
    #:   阶段行条带只有 614×**59** px ⇒ ppocrv5 掉字（「（6/13）第二位面-战斗」读成
    #:   「6/13)第一位面战汇」）⇒ `_parse_stage` 全 None ⇒ 战斗区判不出来、过区判定失效。
    #:   所以在**引擎入口**统一兜底：小图先放大，不依赖每个调用点记得。
    MIN_TEXT_PX = 80
    MAX_UPSCALE = 3.0

    @classmethod
    def _need_upscale(cls, w: int, h: int) -> bool:
        """这个输入要不要放大？细长条带一律不放大（2026-12-10 实机）。
    
        阶段行条带 614x59（宽高比 10.4）放大后 ppocrv5 反而读空；
        只有「宽高都不大」的小方块才值得放大。
        """
        if w <= 0 or h <= 0:
            return False
        if w >= 4 * h:
            return False
        return h < cls.MIN_TEXT_PX

    def _maybe_upscale(self, image_bgr):
        """按最小字高保护放大输入（返回原图或放大后的图；不做其他预处理）。"""
        try:
            import cv2

            h, w = image_bgr.shape[:2]
            if h <= 0 or w <= 0:
                return image_bgr
            factor = 1.0
            # ★ 2026-12-10 实机修正：**细长条带不许放大**。
            #   阶段行条带 614x59（宽高比 10.4）放大 2x 后 ppocrv5 反而读空
            #   （实测：原图读到「·（6/13）第二位面-战斗」，放大后 [] 或只读到后半段）；
            #   放大只对"宽高都不大"的小方块有效（按钮图标之类）。
            if self._need_upscale(w, h):
                factor = min(self.MAX_UPSCALE, self.MIN_TEXT_PX / float(h))
            if factor <= 1.05:
                return image_bgr
            log.debug("OCR 输入过小 %dx%d → 放大 %.2fx", w, h, factor)
            return cv2.resize(image_bgr, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        except Exception:                       # noqa: BLE001
            return image_bgr

    def recognize(self, image_bgr) -> list:
        """返回 M7A 格式的 OCR 结果：``[[box4points, (text, score)], ...]``。"""
        if self._engine is None:
            self._load()
        if self._engine is None:
            if not self._logged:
                log.error("OCR 不可用：%s", self.last_error)
                self._logged = True
            return []
        result = self._engine.ocr(self._maybe_upscale(image_bgr), cls=False)
        if not result:
            return []
        # onnxocr 返回 [[[box, (text, score)], ...]]，摊平成 M7A 的 [[box, (text, score)], ...]
        first = result[0]
        return list(first) if first else []


# ---------------------------------------------------------------------------
# Automation
# ---------------------------------------------------------------------------
class Automation:
    """M7A ``auto`` 的替身。签名与默认值逐字对齐源码。"""

    def __init__(self):
        # —— M7A 同名属性 ——
        self.screenshot = None            # PIL.Image（RGB），M7A 里也是 PIL
        self.screenshot_pos = (0, 0, 0, 0)  # (left, top, width, height)
        self._ocr_pos = None       # ★ 2026-12-17：OCR 结果所属截图的 pos（竞态修复）
        self._ocr_factor = None
        self.screenshot_scale_factor = 1.0
        self.ocr_result: list = []
        self.matched_text: str | None = None

        # —— 内部状态 ——
        self._frame_full_width = 0        # 整帧（未裁剪）宽度，尺度扫描要用
        self._img_cache: dict = {}
        self._yolo_sessions: dict = {}
        self._ocr = _OcrEngine()
        self._input = _InputSender()
        self._injected_frame = None       # 离线回放 / 外部帧提供者
        self._injected_origin = (0, 0)
        self.last_match: dict | None = None  # 最近一次匹配的分数/框/尺度，便于核对
        self.last_yolo: list = []
        self._last_screenshot_ms: float | None = None

        atexit.register(self.release_all_keys)

    # ==================================================================
    # 截图
    # ==================================================================
    @property
    def png(self):
        """当前截图的 PNG 字节（通知/存档用）。"""
        if self.screenshot is None:
            return None
        import io
        buffer = io.BytesIO()
        self.screenshot.save(buffer, format="PNG")
        return buffer.getvalue()

    def _pil(self) -> Image.Image:
        if self.screenshot is None:
            raise RuntimeError(
                "当前没有可用截图：先调用 take_screenshot()，"
                "或用 _set_screenshot_for_test(img) 注入一帧"
            )
        image = self.screenshot
        if isinstance(image, Image.Image):
            return image if image.mode == "RGB" else image.convert("RGB")
        array = np.asarray(image)
        return Image.fromarray(array[:, :, ::-1] if array.ndim == 3 else array)

    def take_screenshot(self, crop=(0, 0, 1, 1), use_background_screenshot=None,
                        prefer_frame_screenshot=True):
        """截取游戏窗口（或回放注入帧）并更新 ``screenshot`` / ``screenshot_pos``。

        :param crop: ``(x, y, w, h)`` 相对比例。注意是宽高，不是右下角。
        """
        started = time.perf_counter()

        if self._injected_frame is not None:
            image, pos = self._crop_injected(crop)
            self.screenshot = image
            self.screenshot_pos = pos
            self.screenshot_scale_factor = 1.0
            self._frame_full_width = self._injected_frame.width
            self._last_screenshot_ms = (time.perf_counter() - started) * 1000
            return image, pos, 1.0

        result = Screenshot.take_screenshot(
            cfg.game_title_name,
            crop=crop,
            use_background_screenshot=use_background_screenshot,
            prefer_frame_screenshot=prefer_frame_screenshot,
        )
        if not result:
            self._last_screenshot_ms = (time.perf_counter() - started) * 1000
            raise RuntimeError(
                f"截图失败：未找到游戏窗口 {cfg.game_title_name!r}"
                "（可用 auto._set_screenshot_for_test() 离线回放）"
            )

        image, pos, scale_factor = result
        self.screenshot = image if isinstance(image, Image.Image) else Image.fromarray(image)
        self.screenshot_pos = tuple(int(v) for v in pos)
        self.screenshot_scale_factor = float(scale_factor or 1.0)

        full = getattr(Screenshot, "last_full_size", None)
        if full:
            self._frame_full_width = int(full[0])
        elif crop[2]:
            self._frame_full_width = int(round(self.screenshot_pos[2] / crop[2]))
        else:
            self._frame_full_width = self.screenshot_pos[2]

        self._last_screenshot_ms = (time.perf_counter() - started) * 1000
        return self.screenshot, self.screenshot_pos, self.screenshot_scale_factor

    def _crop_injected(self, crop):
        frame = self._injected_frame
        width, height = frame.size
        left = int(width * crop[0])
        top = int(height * crop[1])
        crop_width = max(1, int(width * crop[2]))
        crop_height = max(1, int(height * crop[3]))
        image = frame.crop((left, top, left + crop_width, top + crop_height))
        pos = (self._injected_origin[0] + left,
               self._injected_origin[1] + top,
               crop_width, crop_height)
        return image, pos

    def _set_screenshot_for_test(self, image, pos=(0, 0)):
        """**测试/离线回放专用**：注入一帧整窗画面。

        :param image: ``PIL.Image`` / ``numpy.ndarray`` / 图片路径
        :param pos:   该帧左上角在屏幕上的坐标（离线回放用 ``(0, 0)``）
        """
        if isinstance(image, (str, os.PathLike)):
            image = Image.open(image)
        elif not isinstance(image, Image.Image):
            array = np.asarray(image)
            if array.ndim == 3 and array.shape[2] == 3:
                array = array[:, :, ::-1]  # 约定 ndarray 是 BGR（cv2.imread 的习惯）
            image = Image.fromarray(array)
        if image.mode != "RGB":
            image = image.convert("RGB")

        self._injected_frame = image
        self._injected_origin = (int(pos[0]), int(pos[1]))
        self.screenshot = image
        self.screenshot_pos = (int(pos[0]), int(pos[1]), image.width, image.height)
        self.screenshot_scale_factor = 1.0
        self._frame_full_width = image.width
        log.debug("已注入回放帧 %sx%s，原点 %s", image.width, image.height, pos)
        return self.screenshot

    def clear_injected_screenshot(self) -> None:
        """退出离线回放模式，恢复真实截图。"""
        self._injected_frame = None

    def calculate_crop_with_pos(self, left_top, size):
        """由左上角坐标 + 尺寸反算 ``take_screenshot`` 要的 crop 比例（M7A 同名）。"""
        left, top, width, height = Screenshot.get_window_region(
            Screenshot.get_window(cfg.game_title_name)
        )
        return ((left_top[0] - left) / width,
                (left_top[1] - top) / height,
                size[0] / width,
                size[1] / height)

    # ==================================================================
    # 图像工具
    # ==================================================================
    def _bgr(self) -> np.ndarray:
        """把当前截图转成 cv2 惯用的 BGR ndarray。

        M7A 里写的是 ``cv2.cvtColor(np.array(pil_rgb), cv2.COLOR_BGR2RGB)``，
        那是「按 BGR 解释 RGB → 结果等于通道对调」，效果与 RGB2BGR 相同，
        这里直接用语义正确的 ``COLOR_RGB2BGR``。
        """
        return cv2.cvtColor(np.asarray(self._pil()), cv2.COLOR_RGB2BGR)

    def _scale_candidates(self, resource_name: str | None = None) -> list[float]:
        """尺度候选：默认以「整帧宽 / 1880」为中心 ±8% 取 5 点。"""
        if resource_name:
            calibrated = paths.CALIBRATED_SCALES.get(str(resource_name))
            if calibrated:
                return [float(calibrated)]
        width = self._frame_full_width or (
            self.screenshot_pos[2] if len(self.screenshot_pos) >= 3 else 0
        )
        return paths.scale_candidates(width)

    def _load_template(self, path):
        """读模板并缓存（BGR）。模板带 alpha 时丢弃 alpha —— 见 README。"""
        key = str(path)
        cached = self._img_cache.get(key)
        if cached is not None:
            return cached
        raw = cv2.imread(key, cv2.IMREAD_UNCHANGED)
        if raw is None:
            raise FileNotFoundError(f"读取模板失败：{key}")
        if raw.ndim == 3 and raw.shape[2] == 4:
            # alpha 全 255 的模板直接丢弃；有透明像素的也不做 mask 匹配
            # （M7A 对带 mask 的模板用 TM_SQDIFF，分数越低越好，与阈值 0.9 的
            #  语义相反；本层统一走 TM_CCOEFF_NORMED，分数越高越好）。
            raw = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
        elif raw.ndim == 2:
            raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
        self._img_cache[key] = raw
        return raw

    @staticmethod
    def _resize_template(template, scale: float):
        if scale == 1.0:
            return template
        return cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    def calculate_positions(self, template, max_loc, relative=False, scale_factor=None):
        """由匹配位置反算 ``((left, top), (right, bottom))``。

        与 M7A 的差别：M7A 用**未缩放**模板的宽高当框尺寸（尺度扫描时框会偏），
        这里用实际参与匹配的缩放后模板尺寸 —— 尺度对齐之后这更准。
        """
        try:
            height, width = template.shape[:2]
        except Exception:
            width, height = template

        factor = self.screenshot_scale_factor if not relative else 1
        factor = factor or 1
        offset_x = self.screenshot_pos[0] * (not relative)
        offset_y = self.screenshot_pos[1] * (not relative)
        top_left = (int(max_loc[0] / factor) + offset_x, int(max_loc[1] / factor) + offset_y)
        bottom_right = (int(max_loc[0] / factor) + offset_x + int(width / factor),
                        int(max_loc[1] / factor) + offset_y + int(height / factor))
        return top_left, bottom_right

    # ==================================================================
    # 模板匹配
    # ==================================================================
    def find_image_element(self, target, threshold, scale_range=None, relative=False,
                           cacheable=True):
        """模板匹配（带尺度扫描）。返回 ``(top_left, bottom_right, score)``。"""
        self.last_match = None
        path = paths.resolve_asset(target)
        try:
            template = self._load_template(path)
        except Exception as exc:
            log.error("寻找图片出错：%s", exc)
            return None, None, None

        screenshot = self._bgr()
        if scale_range:
            scales = [float(value) for value in np.arange(scale_range[0],
                                                          scale_range[1] + 0.0001, 0.05)]
        else:
            scales = self._scale_candidates(target)

        best = (-math.inf, None, None, None)  # (score, loc, scaled_template, scale)
        for scale in scales:
            scaled = self._resize_template(template, scale)
            if scaled.shape[0] > screenshot.shape[0] or scaled.shape[1] > screenshot.shape[1]:
                log.debug("模板缩放后 %sx%s 大于截图，跳过 scale=%.4f",
                          scaled.shape[1], scaled.shape[0], scale)
                continue
            try:
                result = cv2.matchTemplate(screenshot, scaled, cv2.TM_CCOEFF_NORMED)
            except cv2.error as exc:
                log.debug("scale=%.4f 匹配失败：%s", scale, exc)
                continue
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if max_val > best[0]:
                best = (max_val, max_loc, scaled, scale)

        if best[1] is None:
            log.debug("目标图片：%s 全部尺度都匹配失败", target)
            return None, None, None

        score, loc, scaled, scale = best
        top_left, bottom_right = self.calculate_positions(scaled, loc, relative)
        self.last_match = {
            "resource": str(target),
            "score": round(float(score), 6),
            "scale": round(float(scale), 6),
            "box": (top_left, bottom_right),
        }
        log.debug("目标图片：%s 相似度：%.4f 阈值：%s 尺度：%.4f",
                  str(target).replace("assets/images/", ""), score, threshold, scale)

        if threshold is None or score >= threshold:
            return top_left, bottom_right, float(score)
        return None, None, float(score)

    def generate_black_white_map(self, pixel_bgr) -> np.ndarray:
        """生成「与目标像素相近」的黑白图（M7A 同名）。"""
        screenshot = cv2.cvtColor(np.asarray(self._pil()), cv2.COLOR_RGB2BGR)
        bw_map = np.zeros(screenshot.shape[:2], dtype=np.uint8)
        bw_map[np.sum((screenshot.astype(np.int32) - np.asarray(pixel_bgr, dtype=np.int32)) ** 2,
                      axis=-1) <= 800] = 255
        return bw_map

    @staticmethod
    def _rects_intersect(top_left1, bottom_right1, top_left2, bottom_right2) -> bool:
        """M7A ``ImageUtils.intersected`` 的等价实现（含边界接触即算相交）。"""
        if top_left1[0] > bottom_right2[0] or top_left2[0] > bottom_right1[0]:
            return False
        if top_left1[1] > bottom_right2[1] or top_left2[1] > bottom_right1[1]:
            return False
        return True

    @classmethod
    def _filter_overlapping_matches(cls, locations, template_size):
        matches = []
        width, height = template_size
        for top_left in zip(*locations[::-1]):
            bottom_right = (top_left[0] + width, top_left[1] + height)
            overlapped = any(
                cls._rects_intersect(top_left, bottom_right,
                                     (match[0], match[1]),
                                     (match[0] + width, match[1] + height))
                for match in matches
            )
            if not overlapped:
                matches.append((int(top_left[0]), int(top_left[1])))
        return matches

    def _count_matches(self, bw_map, template, threshold):
        result = cv2.matchTemplate(bw_map, template, cv2.TM_CCOEFF_NORMED)
        # 二值图上 TM_CCOEFF_NORMED 可能出 NaN/Inf，先压掉再比阈值
        result[~np.isfinite(result)] = -1
        locations = np.where(result >= threshold)
        matches = self._filter_overlapping_matches(locations, template.shape[::-1])
        peak = float(result.max()) if result.size else -1.0
        return len(matches), peak

    def find_image_and_count(self, target, threshold=0.8, pixel_bgr=None):
        """数屏幕上与 ``pixel_bgr`` 相近、且形状匹配模板的区域个数（M7A ``image_count``）。"""
        path = paths.resolve_asset(target)
        template_gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if template_gray is None:
            log.error("读取图片失败：%s", path)
            return None
        if pixel_bgr is None:
            log.warning("image_count 缺少 pixel_bgr，退化为全图黑白图（恒 255）")
            bw_map = np.full(self._pil().size[::-1], 255, dtype=np.uint8)
        else:
            bw_map = self.generate_black_white_map(pixel_bgr)

        best = (-1.0, 0, 1.0)
        for scale in self._scale_candidates(target):
            scaled = self._resize_template(template_gray, scale)
            if scaled.shape[0] > bw_map.shape[0] or scaled.shape[1] > bw_map.shape[1]:
                continue
            try:
                count, peak = self._count_matches(bw_map, scaled, threshold)
            except cv2.error as exc:
                log.debug("image_count scale=%.4f 失败：%s", scale, exc)
                continue
            if peak > best[0]:
                best = (peak, count, scale)

        log.debug("目标图片：%s 匹配数量：%s 阈值：%s 尺度：%.4f",
                  target, best[1], threshold, best[2])
        self.last_match = {"resource": str(target), "count": best[1],
                           "score": round(best[0], 6), "scale": round(best[2], 6)}
        return best[1]

    def find_image_with_multiple_targets(self, target, threshold, scale_range=None,
                                         relative=False, mask_top_right_ratio=None):
        """同一模板的多目标匹配，返回 ``[((l, t), (r, b)), ...]``（M7A 同名）。"""
        path = paths.resolve_asset(target)
        try:
            template = self._load_template(path)
        except Exception as exc:
            log.error("寻找图片出错：%s", exc)
            return []

        screenshot = self._bgr()
        if scale_range:
            scales = [float(value) for value in np.arange(scale_range[0],
                                                          scale_range[1] + 0.0001, 0.05)]
        else:
            scales = self._scale_candidates(target)

        # 先选出峰值分最高的尺度，再在该尺度上取全部命中点：
        # 逐尺度取「命中数最多」很容易被噪声放大，用峰值更稳。
        best = (-math.inf, None, None)
        for scale in scales:
            scaled = self._resize_template(template, scale)
            if scaled.shape[0] > screenshot.shape[0] or scaled.shape[1] > screenshot.shape[1]:
                continue
            mask = None
            if mask_top_right_ratio is not None:
                side = max(1, round(min(scaled.shape[:2]) * mask_top_right_ratio))
                mask = np.full(scaled.shape[:2], 255, dtype=np.uint8)
                mask[:side, -side:] = 0
            try:
                result = cv2.matchTemplate(screenshot, scaled, cv2.TM_CCOEFF_NORMED, mask=mask)
            except cv2.error as exc:
                log.debug("multi scale=%.4f 失败：%s", scale, exc)
                continue
            result[~np.isfinite(result)] = -1
            peak = float(result.max()) if result.size else -1.0
            if peak > best[0]:
                best = (peak, scaled, scale)

        if best[1] is None:
            return []

        score, scaled, scale = best
        if threshold is not None and score < threshold:
            log.debug("目标图片：%s 最高分 %.4f 未达阈值 %s", target, score, threshold)
            return []

        mask = None
        if mask_top_right_ratio is not None:
            side = max(1, round(min(scaled.shape[:2]) * mask_top_right_ratio))
            mask = np.full(scaled.shape[:2], 255, dtype=np.uint8)
            mask[:side, -side:] = 0
        result = cv2.matchTemplate(screenshot, scaled, cv2.TM_CCOEFF_NORMED, mask=mask)
        result[~np.isfinite(result)] = -1
        locations = np.where(result >= threshold)
        matches = []
        for loc in self._filter_overlapping_matches(locations, scaled.shape[::-1]):
            matches.append(self.calculate_positions(scaled, loc, relative))
        log.debug("目标图片：%s 多点匹配 %s 个（尺度 %.4f，峰值 %.4f）",
                  target, len(matches), scale, score)
        return matches

    # ==================================================================
    # HSV（M7A 原样逻辑）
    # ==================================================================
    def find_hsv_element(self, target, relative=False):
        lower, upper = target
        img = cv2.cvtColor(np.asarray(self._pil()), cv2.COLOR_RGB2BGR)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.asarray(lower), np.asarray(upper))

        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        if num_labels <= 1:
            return None, None

        max_area = 0
        best_box = None
        for index in range(1, num_labels):
            x, y, box_width, box_height, area = stats[index]
            if area > max_area:
                max_area = area
                best_box = (int(x), int(y), int(box_width), int(box_height))

        if best_box is None:
            return None, None

        x, y, box_width, box_height = best_box
        factor = self.screenshot_scale_factor if not relative else 1
        factor = factor or 1
        offset_x = self.screenshot_pos[0] * (not relative)
        offset_y = self.screenshot_pos[1] * (not relative)
        top_left = (int(x / factor) + offset_x, int(y / factor) + offset_y)
        bottom_right = (int((x + box_width) / factor) + offset_x,
                        int((y + box_height) / factor) + offset_y)
        return top_left, bottom_right

    # ==================================================================
    # OCR
    # ==================================================================
    def perform_ocr(self, *, raise_on_error=False) -> None:
        """刷新 ``ocr_result``（M7A 同名）。异常时置空并记录，不吞成假成功。

        ★ 2026-12-17（实机 22:14 / 23:55 怪坐标根因）：把「**这张图**对应的 offset/scale」
        记在 OCR 结果身上（`_ocr_pos` / `_ocr_factor`）。`calculate_text_position` 一律用它们，
        不用「算的时候」的 `screenshot_pos` —— 入口线程 OCR 那 0.3~0.6s 里，主线程
        `_screen_kind()` 的 `_enemy_info_open()` → `auto.take_screenshot()` 会把
        `screenshot_pos` 重置成 (0,0)：22:14 (211,312)=真实(364,474)−crop原点(153,162)、
        23:55 (151,201)=真实(1341,795)−(1190,594)，两次恰好等于各自的 crop 原点（偏移丢失）。
        """
        try:
            self._ocr_pos = tuple(self.screenshot_pos)
            self._ocr_factor = self.screenshot_scale_factor
            # 截图是 PIL RGB，OCR 走 BGR（cv2.imread 习惯）
            self.ocr_result = self._ocr.recognize(self._bgr()) or []
            if not self.ocr_result:
                log.debug("未识别出任何文字")
        except Exception as exc:
            self.ocr_result = []
            if raise_on_error:
                raise
            log.error("OCR识别失败：%s", exc)

    def calculate_text_position(self, box, relative):
        """OCR 框 -> ``(top_left, bottom_right)``（M7A 同名）。

        ★ 2026-12-17：偏移/缩放用 perform_ocr 当时记下的 `_ocr_pos` / `_ocr_factor`
        （没有记录时才退回当前值，兼容直接调用的老路径）。
        """
        _pos = getattr(self, "_ocr_pos", None) or self.screenshot_pos
        _fac = getattr(self, "_ocr_factor", None)
        if _fac is None:
            _fac = self.screenshot_scale_factor
        factor = _fac if not relative else 1
        factor = factor or 1
        offset_x = _pos[0] * (not relative)
        offset_y = _pos[1] * (not relative)
        top_left = (int(box[0][0] / factor) + offset_x, int(box[0][1] / factor) + offset_y)
        bottom_right = (int(box[2][0] / factor) + offset_x, int(box[2][1] / factor) + offset_y)
        return top_left, bottom_right

    @staticmethod
    def is_text_match(text, targets, include):
        if include:
            for target in targets:
                if target in text:
                    return True, target
            return False, None
        return (text in targets, text if text in targets else None)

    def search_text_in_ocr_results(self, targets, include, relative):
        for target in targets:
            for box, (text, confidence) in self.ocr_result:
                matched = target in text if include else text == target
                if matched:
                    self.matched_text = target
                    log.debug("目标文字：%s 相似度：%.2f", target, confidence)
                    return self.calculate_text_position(box, relative)
        log.debug("目标文字：%s 未找到匹配文字", ", ".join(targets))
        return None, None

    def find_text_element(self, target, include, need_ocr=True, relative=False):
        targets = [target] if isinstance(target, str) else list(target)
        if need_ocr:
            self.perform_ocr()
        return self.search_text_in_ocr_results(targets, include, relative)

    def get_all_text(self, crop=(0, 0, 1, 1), joiner="") -> str:
        """截图 + OCR，把同一块里的**所有文字按 x 拼成一行**（M7A 没有这个）。

        ★ 2026-12-10 实机：`get_single_line_text` 只返回**第一段**文字，而阶段行会被
          OCR 切成两段（'(6/13）' + '位面-战斗'）⇒ 只拿到后半段 ⇒ 解析必然失败。
          这里把同一 crop 内所有文字按中心 x 排序后拼接，才是一整行。
        """
        self.take_screenshot(crop)
        try:
            results = self._ocr.recognize(self._bgr())
        except Exception as exc:  # noqa: BLE001
            log.error("OCR 执行失败：%s", exc)
            return ""
        items = []
        for box, (text, _score) in results:
            try:
                xs = [float(pt[0]) for pt in box]
                items.append((sum(xs) / len(xs), text or ""))
            except Exception:  # noqa: BLE001
                items.append((0.0, text or ""))
        items.sort(key=lambda it: it[0])
        return joiner.join(s.strip() for _x, s in items if s.strip())

    def get_single_line_text(self, crop=(0, 0, 1, 1), blacklist=None, max_retries=3,
                             retry_delay=0.0):
        """截图 + OCR，返回第一条文本（M7A 同名）。识别不到返回 None。"""
        for attempt in range(max_retries):
            self.take_screenshot(crop)
            try:
                results = self._ocr.recognize(self._bgr())
            except Exception as exc:
                log.error("OCR 执行失败：%s", exc)
                results = []
            for _, (text, _score) in results:
                if not blacklist or all(char != text for char in blacklist):
                    return text
            if retry_delay > 0 and attempt < max_retries - 1:
                time.sleep(retry_delay)
        log.debug("OCR未识别到任何文字")
        return None

    # ==================================================================
    # YOLO
    # ==================================================================
    def _get_yolo_session(self, model_path):
        """获取/创建 YOLO 会话：**先 DML 后 CPU**（任务要求）。"""
        key = str(model_path)
        session = self._yolo_sessions.get(key)
        if session is not None:
            return session

        import onnxruntime as ort
        available = set(ort.get_available_providers())
        attempts = []
        if "DmlExecutionProvider" in available:
            attempts.append(["DmlExecutionProvider", "CPUExecutionProvider"])
        attempts.append(["CPUExecutionProvider"])

        last_error = None
        for providers in attempts:
            started = time.perf_counter()
            try:
                session = ort.InferenceSession(key, providers=providers)
            except Exception as exc:
                last_error = exc
                log.warning("YOLO 会话创建失败（%s）：%s", providers[0], exc)
                continue
            log.info("YOLO 会话就绪（%s，%.0f ms）", providers[0],
                     (time.perf_counter() - started) * 1000)
            self._yolo_sessions[key] = session
            return session

        raise RuntimeError(f"YOLO 模型加载失败：{key}（{last_error}）")

    @staticmethod
    def _normalize_yolo_input_size(input_size):
        if input_size is None:
            return None
        if isinstance(input_size, (list, tuple)):
            if len(input_size) != 2:
                raise ValueError("input_size 列表或元组必须包含两个值")
            input_w, input_h = (int(value) for value in input_size)
        else:
            input_w = input_h = int(input_size)
        if input_w <= 0 or input_h <= 0:
            raise ValueError("input_size 必须大于 0")
        return input_w, input_h

    @staticmethod
    def _yolo_model_input_size(session):
        shape = session.get_inputs()[0].shape
        if len(shape) < 4:
            return None
        height, width = shape[2], shape[3]
        if not isinstance(height, (int, np.integer)) or not isinstance(width, (int, np.integer)):
            return None
        return int(width), int(height)

    def _resolve_yolo_input_size(self, session, input_size=None):
        requested = self._normalize_yolo_input_size(input_size)
        model_size = self._yolo_model_input_size(session)
        if model_size is not None:
            if requested is not None and requested != model_size:
                log.warning("YOLO input_size=%sx%s 与模型 %sx%s 不一致，用模型尺寸",
                            requested[0], requested[1], model_size[0], model_size[1])
            return model_size
        return requested or (640, 640)

    @staticmethod
    def _yolo_preprocess(img, input_size=640):
        """letterbox 到 640x640：等比缩放 + 灰 114 填充 + BGR->RGB + CHW + /255。

        为什么必须 letterbox 而不是直接 resize：
        模型是按「等比缩放 + 灰边」训练的，直接拉成 640x640 会把 16:9 的
        1600x900 压成 1:1，门的宽高比全变，置信度会明显掉。
        """
        input_w, input_h = Automation._normalize_yolo_input_size(input_size)
        orig_h, orig_w = img.shape[:2]
        scale = min(input_w / orig_w, input_h / orig_h)
        new_w, new_h = int(orig_w * scale), int(orig_h * scale)
        resized = cv2.resize(img, (new_w, new_h))
        canvas = np.full((input_h, input_w, 3), 114, dtype=np.uint8)
        canvas[:new_h, :new_w] = resized
        tensor = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
        return np.expand_dims(tensor, axis=0), scale

    @staticmethod
    def _get_yolo_target_config(target):
        model_path = target["model_path"]
        names = target["names"]
        target_class = target.get("target_class")
        if isinstance(target_class, str):
            target_class = [target_class]
        return model_path, names, target_class, target.get("input_size")

    @staticmethod
    def _yolo_postprocess(preds, scale, names, target_classes, threshold):
        """输出 ``[(cls_name, score, x1, y1, x2, y2), ...]``，坐标已除回原图尺度。"""
        results = []
        for det in preds:
            x1, y1, x2, y2, score, cls_id = det
            if score < threshold:
                continue
            cls_id = int(cls_id)
            if cls_id >= len(names):
                continue
            cls_name = names[cls_id]
            if target_classes is not None and cls_name not in target_classes:
                continue
            results.append((cls_name, float(score),
                            x1 / scale, y1 / scale, x2 / scale, y2 / scale))
        results.sort(key=lambda item: item[1], reverse=True)
        return results

    def _yolo_box_to_pos(self, x1, y1, x2, y2, relative):
        factor = self.screenshot_scale_factor if not relative else 1
        factor = factor or 1
        offset_x = self.screenshot_pos[0] * (not relative)
        offset_y = self.screenshot_pos[1] * (not relative)
        return ((int(x1 / factor) + offset_x, int(y1 / factor) + offset_y),
                (int(x2 / factor) + offset_x, int(y2 / factor) + offset_y))

    def _yolo_run(self, target, threshold):
        """跑一次推理，返回后处理结果（同时缓存到 ``last_yolo``）。"""
        model_path, names, target_classes, input_size = self._get_yolo_target_config(target)
        session = self._get_yolo_session(paths.resolve_asset(model_path))
        img = self._bgr()
        input_size = self._resolve_yolo_input_size(session, input_size)
        tensor, scale = self._yolo_preprocess(img, input_size)
        outputs = session.run(None, {session.get_inputs()[0].name: tensor})
        predictions = outputs[0][0]
        results = self._yolo_postprocess(predictions, scale, names, target_classes, threshold)
        self.last_yolo = [
            {"class": name, "score": round(score, 6),
             "box": (round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2))}
            for name, score, x1, y1, x2, y2 in results
        ]
        return results, target_classes

    def find_yolo_element(self, target, threshold=0.25, relative=False):
        """取置信度最高的目标；找不到返回 ``(None, None)``（与 M7A 一致）。"""
        try:
            results, target_classes = self._yolo_run(target, threshold)
            if not results:
                log.debug("YOLO未检测到目标：%s 阈值：%s",
                          ", ".join(target_classes) if target_classes else "any", threshold)
                return None, None
            cls_name, score, x1, y1, x2, y2 = results[0]
            log.debug("YOLO检测：%s 置信度：%.5f", cls_name, score)
            return self._yolo_box_to_pos(x1, y1, x2, y2, relative)
        except Exception as exc:
            log.error("YOLO查找出错：%s", exc)
            return None, None

    def find_yolo_with_multiple_targets(self, target, threshold=0.25, relative=False):
        """返回所有命中目标的框列表（M7A 同名）。"""
        try:
            results, target_classes = self._yolo_run(target, threshold)
            if not results:
                log.debug("YOLO未检测到目标：%s 阈值：%s",
                          ", ".join(target_classes) if target_classes else "any", threshold)
                return []
            return [self._yolo_box_to_pos(x1, y1, x2, y2, relative)
                    for _cls, _score, x1, y1, x2, y2 in results]
        except Exception as exc:
            log.error("YOLO查找出错：%s", exc)
            return []

    # ==================================================================
    # 最小距离文本（M7A 同名）
    # ==================================================================
    def calculate_text_position2(self, pos):
        factor = self.screenshot_scale_factor or 1
        top_left = (int(pos[0][0] / factor) + self.screenshot_pos[0],
                    int(pos[0][1] / factor) + self.screenshot_pos[1])
        bottom_right = (int(pos[2][0] / factor) + self.screenshot_pos[0],
                        int(pos[2][1] / factor) + self.screenshot_pos[1])
        return top_left, bottom_right

    @staticmethod
    def is_position_matched(target_pos, source_pos, position):
        dx = target_pos[0][0] - source_pos[0]
        dy = target_pos[0][1] - source_pos[1]
        if position == "bottom_right":
            return dx > 0 and dy > 0
        if position == "top_left":
            return dx < 0 and dy < 0
        if position == "bottom_left":
            return dx < 0 and dy > 0
        if position == "top_right":
            return dx > 0 and dy < 0
        if position == "right":
            return dx > 0 and abs(dy) < 10
        if position == "left":
            return dx < 0 and abs(dy) < 10
        if position == "top":
            return dy < 0 and abs(dx) < 10
        if position == "bottom":
            return dy > 0 and abs(dx) < 10
        return False

    def find_target_near_source(self, target, include, source_pos, position):
        targets = [target] if isinstance(target, str) else list(target)
        min_distance = math.inf
        target_pos = None
        for box in self.ocr_result:
            text, _ = box[1]
            matched, matched_text = self.is_text_match(text, targets, include)
            if not matched:
                continue
            pos = box[0]
            if self.is_position_matched(pos, source_pos, position):
                distance = math.hypot(pos[0][0] - source_pos[0], pos[0][1] - source_pos[1])
                if distance < min_distance:
                    self.matched_text = matched_text
                    min_distance = distance
                    target_pos = pos
        if target_pos is None:
            log.debug("目标文字：%s 未找到匹配文字", ", ".join(targets))
            return None, None
        return self.calculate_text_position2(target_pos)

    def find_source_position(self, source, source_type, include):
        if source_type == "text":
            for box in self.ocr_result:
                text, confidence = box[1]
                matched, _ = self.is_text_match(text, [source], include)
                if matched:
                    log.debug("目标文字：%s 相似度：%.2f", source, confidence)
                    return box[0][0]
        elif source_type == "image":
            top_left, _bottom_right, _score = self.find_image_element(source, 0.7, None, True)
            return top_left
        return None

    def find_min_distance_text_element(self, target, source, source_type, include,
                                       need_ocr=True, position="bottom_right"):
        if need_ocr:
            self.perform_ocr()
        source_pos = self.find_source_position(source, source_type, include)
        if source_pos is None:
            log.debug("目标内容：%s 未找到", source)
            return None, None
        return self.find_target_near_source(target, include, source_pos, position)

    # ==================================================================
    # find_element（统一入口）
    # ==================================================================
    def find_element(self, target, find_type, threshold=None, max_retries=1,
                     crop=(0, 0, 1, 1), take_screenshot=True, relative=False,
                     scale_range=None, include=None, need_ocr=True, source=None,
                     source_type=None, pixel_bgr=None, position="bottom_right",
                     retry_delay: float = 1.0, use_background_screenshot=None,
                     prefer_frame_screenshot=True, mask_top_right_ratio=None):
        """查找元素（签名与 M7A 逐字一致）。

        找不到时返回 **None**（不是 ``(None, None)``）—— 这是 M7A 的真实行为，
        移植代码里到处是 ``if auto.find_element(...)`` / ``if result := ...``，
        返回二元组会被当成「找到了」而走到 ``click_element_with_pos(None)``。
        """
        take_screenshot = take_screenshot and need_ocr
        max_retries = 1 if not take_screenshot else max_retries

        for attempt in range(max_retries):
            if take_screenshot:
                self.take_screenshot(crop, use_background_screenshot, prefer_frame_screenshot)

            if find_type in ("image", "image_threshold"):
                top_left, bottom_right, score = self.find_image_element(
                    target, threshold, scale_range, relative)
                if top_left and bottom_right:
                    return score if find_type == "image_threshold" else (top_left, bottom_right)

            elif find_type in ("text", "ocr"):
                # "ocr" 只是 "text" 的别名，方便我们自己代码可读
                top_left, bottom_right = self.find_text_element(target, include, need_ocr, relative)
                if top_left and bottom_right:
                    return top_left, bottom_right

            elif find_type == "min_distance_text":
                top_left, bottom_right = self.find_min_distance_text_element(
                    target, source, source_type, include, need_ocr, position)
                if top_left and bottom_right:
                    return top_left, bottom_right

            elif find_type == "crop":
                factor = self.screenshot_scale_factor or 1
                offset_x = self.screenshot_pos[0] * (not relative)
                offset_y = self.screenshot_pos[1] * (not relative)
                image = self._pil()
                top_left = (int(target[0] * image.width / factor) + offset_x,
                            int(target[1] * image.height / factor) + offset_y)
                bottom_right = (int((target[0] + target[2]) * image.width / factor) + offset_x,
                                int((target[1] + target[3]) * image.height / factor) + offset_y)
                return top_left, bottom_right

            elif find_type == "hsv":
                top_left, bottom_right = self.find_hsv_element(target, relative)
                if top_left and bottom_right:
                    return top_left, bottom_right

            elif find_type == "yolo":
                top_left, bottom_right = self.find_yolo_element(target, threshold or 0.25, relative)
                if top_left and bottom_right:
                    return top_left, bottom_right

            elif find_type == "image_count":
                return self.find_image_and_count(target, threshold, pixel_bgr)

            elif find_type == "image_with_multiple_targets":
                return self.find_image_with_multiple_targets(
                    target, threshold, scale_range, relative,
                    mask_top_right_ratio=mask_top_right_ratio)

            elif find_type == "yolo_with_multiple_targets":
                return self.find_yolo_with_multiple_targets(target, threshold or 0.25, relative)

            else:
                raise NotImplementedError(
                    f"m7a_compat.find_element 不支持 find_type={find_type!r}；"
                    "已支持：image / image_threshold / text(ocr) / hsv / yolo / "
                    "yolo_with_multiple_targets / image_with_multiple_targets / "
                    "image_count / crop / min_distance_text"
                )

            if attempt < max_retries - 1:
                time.sleep(retry_delay)

        return None

    # ==================================================================
    # 输入
    # ==================================================================
    def release_all_keys(self, why: str = "atexit") -> None:
        """释放所有仍按住的键/鼠标按钮（强制兜底，防「角色自己一直走」）。"""
        try:
            self._input.release_all_keys(why)
        except Exception as exc:  # 进程退出阶段不能再抛
            log.debug("释放按键失败：%s", exc)

    def press_key(self, key, wait_time=0.2) -> bool:
        """按一下键并保持 ``wait_time`` 秒（M7A 默认 0.2）。"""
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        if not self._input.key_down(key):
            return False
        try:
            time.sleep(float(wait_time or 0))
        finally:
            released = self._input.key_up(key)
        log.debug("键盘按下 %s（保持 %.2fs）", key, float(wait_time or 0))
        return released

    def press_key_down(self, key) -> bool:
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        log.debug("键盘按下 %s", key)
        return self._input.key_down(key)

    def press_key_up(self, key) -> bool:
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        log.debug("键盘释放 %s", key)
        return self._input.key_up(key)

    def press_mouse(self, wait_time=0.2) -> bool:
        """在当前位置按下左键并保持 ``wait_time`` 秒（M7A 同名）。"""
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        if not self._input.mouse_down():
            return False
        try:
            time.sleep(float(wait_time or 0))
        finally:
            released = self._input.mouse_up()
        return released

    def mouse_click(self, x, y) -> bool:
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        if not self._input.mouse_down(int(x), int(y)):
            return False
        ok = self._input.mouse_up()
        log.debug("鼠标点击 (%s, %s)", x, y)
        return ok

    def mouse_move(self, x, y) -> bool:
        return self._input.mouse_move(int(x), int(y))

    def calculate_click_position(self, coordinates, offset=(0, 0)):
        (left, top), (right, bottom) = coordinates
        return (left + right) // 2 + offset[0], (top + bottom) // 2 + offset[1]

    def click_element_with_pos(self, coordinates, offset=(0, 0), action="click", cnt=1,
                               press_duration: float = 0.0) -> bool:
        """在元素中心点击/按住/移动（M7A 同名）。"""
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        x, y = self.calculate_click_position(coordinates, offset)
        if action not in {"click", "down", "up", "move"}:
            raise ValueError(f"未知的动作类型： {action}")

        duration = max(0.0, float(press_duration or 0.0))
        for _ in range(cnt):
            if action == "click":
                if duration > 0:
                    if not self._input.mouse_down(x, y):
                        return False
                    try:
                        time.sleep(duration)
                    finally:
                        result = self._input.mouse_up()
                else:
                    result = self.mouse_click(x, y)
            elif action == "down":
                result = self._input.mouse_down(x, y)
                if not result:
                    return False
                if duration > 0:
                    time.sleep(duration)
            elif action == "up":
                self._input.mouse_move(x, y)
                result = self._input.mouse_up()
            else:  # move
                result = self._input.mouse_move(x, y)
            if result is False:
                return False
        return True

    def click_element(self, target, find_type, threshold=None, max_retries=1,
                      crop=(0, 0, 1, 1), take_screenshot=True, relative=False,
                      scale_range=None, include=None, need_ocr=True, source=None,
                      source_type=None, pixel_bgr=None, position="bottom_right",
                      offset=(0, 0), action="click", retry_delay: float = 1.0,
                      use_background_screenshot=None, press_duration: float = 0.0,
                      prefer_frame_screenshot=True) -> bool:
        """查找并点击（签名与 M7A 逐字一致）。"""
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        coordinates = self.find_element(
            target, find_type, threshold, max_retries, crop, take_screenshot,
            relative, scale_range, include, need_ocr, source, source_type,
            pixel_bgr, position, retry_delay, use_background_screenshot,
            prefer_frame_screenshot)
        if coordinates:
            return self.click_element_with_pos(coordinates, offset, action,
                                               press_duration=press_duration)
        return False

    def drag_mouse(self, start, end, duration=0.5, end_pause=0.0, repeats=1, *,
                   take_screenshot=True) -> bool:
        """按**归一化坐标**连续拖动（M7A 同名语义，参数校验也照抄）。"""
        _notify_action()          # P1：发过输入 ⇒ 观测快照作废
        duration = float(duration)
        if not math.isfinite(duration) or not 0 <= duration <= 60:
            raise ValueError("滑动时长必须在 0 到 60 秒之间")
        end_pause = float(end_pause)
        if not math.isfinite(end_pause) or not 0 <= end_pause <= 1:
            raise ValueError("拖动末尾停留时长必须在 0 到 1 秒之间")
        if isinstance(repeats, bool) or not isinstance(repeats, int) or not 1 <= repeats <= 10:
            raise ValueError("连续拖动次数必须是 1 到 10 之间的整数")
        if any(not 0 <= value <= 1 for value in (*start, *end)):
            raise ValueError("坐标必须在 0 到 1 之间")

        if take_screenshot:
            self.take_screenshot()

        scale_factor = self.screenshot_scale_factor or 1
        width = int(self.screenshot_pos[2] / scale_factor)
        height = int(self.screenshot_pos[3] / scale_factor)
        if width <= 0 or height <= 0:
            raise RuntimeError("无法获取游戏窗口尺寸")
        offset_x, offset_y = self.screenshot_pos[:2]

        start_xy = (offset_x + min(int(start[0] * width), width - 1),
                    offset_y + min(int(start[1] * height), height - 1))
        end_xy = (offset_x + min(int(end[0] * width), width - 1),
                  offset_y + min(int(end[1] * height), height - 1))

        steps = max(1, int(round(duration * 60)))
        try:
            for index in range(repeats):
                if not self._input.mouse_down(*start_xy):
                    return False
                try:
                    for step in range(1, steps + 1):
                        progress = step / steps
                        if duration > 0:
                            time.sleep(duration / steps)
                        x = round(start_xy[0] + (end_xy[0] - start_xy[0]) * progress)
                        y = round(start_xy[1] + (end_xy[1] - start_xy[1]) * progress)
                        self._input.mouse_move(x, y)
                    if end_pause and index == repeats - 1:
                        time.sleep(end_pause)
                finally:
                    self._input.mouse_up()
        except Exception as exc:
            log.error("鼠标拖动出错：%s", exc)
            raise
        log.debug("鼠标拖动 %s -> %s", start, end)
        return True

    # ==================================================================
    # 其它
    # ==================================================================
    def fill_crop_with_color(self, crop, color, use_background_screenshot=None):
        """截图后把 crop 区域涂成指定颜色，返回处理后的 PIL 截图（M7A 同名）。

        移植代码用它把「右上角小地图/头像框」涂黑，避免 HSV 找门时误命中。
        """
        self.take_screenshot((0, 0, 1, 1), use_background_screenshot)

        image = self._pil().copy()
        array = np.array(image)
        height, width = array.shape[:2]

        if (isinstance(crop, (list, tuple)) and len(crop) == 4
                and all(isinstance(value, (int, float)) for value in crop)):
            crop_list = [crop]
        elif isinstance(crop, (list, tuple)):
            crop_list = list(crop)
        else:
            raise ValueError("crop 参数必须是 (x, y, w, h) 或其列表")

        if not crop_list:
            raise ValueError("crop 列表不能为空")

        if array.ndim == 2:
            fill_value = int(color)
        else:
            channels = array.shape[2]
            if isinstance(color, int):
                fill_value = [color] * channels
            else:
                fill_value = list(color)[:channels]
                if len(fill_value) < channels:
                    fill_value.extend([fill_value[-1]] * (channels - len(fill_value)))

        filled = False
        for index, item in enumerate(crop_list):
            if (not isinstance(item, (list, tuple)) or len(item) != 4
                    or not all(isinstance(value, (int, float)) for value in item)):
                log.warning("无效的 crop 格式，已跳过: index=%s, crop=%s", index, item)
                continue
            x1 = max(0, min(width, int(item[0] * width)))
            y1 = max(0, min(height, int(item[1] * height)))
            x2 = max(0, min(width, int((item[0] + item[2]) * width)))
            y2 = max(0, min(height, int((item[1] + item[3]) * height)))
            if x2 <= x1 or y2 <= y1:
                log.warning("无效的 crop 区域，已跳过: index=%s, crop=%s", index, item)
                continue
            array[y1:y2, x1:x2] = fill_value
            filled = True

        if not filled:
            log.warning("未找到有效的 crop 区域，截图未修改")

        self.screenshot = Image.fromarray(array)
        return self.screenshot

    def is_rgb_ratio_above_threshold(self, crop, rgb, threshold, tolerance=0.0,
                                     take_screenshot=True):
        """判断 crop 内目标 RGB 像素占比是否超阈值（M7A 同名，移植代码未用到但便宜）。"""
        if take_screenshot:
            self.take_screenshot(crop)
        array = np.asarray(self._pil())
        if array.size == 0:
            return False
        ratio_threshold = float(threshold)
        if ratio_threshold > 1:
            ratio_threshold /= 100
        ratio_tolerance = float(tolerance)
        if ratio_tolerance > 1:
            ratio_tolerance /= 100
        target = np.array([int(value) for value in rgb], dtype=np.int16)
        pixels = array[:, :, :3].astype(np.int16)
        matched = np.count_nonzero(
            np.all(np.abs(pixels - target) <= 255 * ratio_tolerance, axis=-1))
        total = pixels.shape[0] * pixels.shape[1]
        return (matched / total if total else 0) > ratio_threshold


#: 模块级单例：移植代码是 ``from sr_od.app.div_uni.m7a_compat import auto``
auto = Automation()

__all__ = ["Automation", "auto"]
