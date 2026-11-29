# -*- coding: utf-8 -*-
"""把 OneDragon 的控制器接到 m7a_compat 上 —— 「脱离 m7a.exe」的最后一环。

为什么不直接用 compat 自带的 SendInput 实现
------------------------------------------------
compat 层原本用 ``SendInput`` + 绝对屏幕坐标自己发键鼠。我们工程已经有成熟的
``PcControllerBase``，而且它掌握着两件 compat 不掌握的事实：

1. **坐标换算**：``click(pos)`` 内部走 ``game_win.game2win_pos()``，
   把「1920x1080 标准坐标」映射到真实窗口坐标 —— 游戏跑 4K 时这一步是必须的。
2. **输入通道选择**：前台走 pyautogui/pynput，后台走手柄或 PostMessage，
   由 ``_game_input_mode`` 决定；compat 自带的实现只认前台 SendInput。

所以我们把 compat 的输入后端**整体替换**成这里的两件东西，而不是让它们各发各的。

设计要点
--------
* 帧来源：``controller.get_screenshot()`` —— 它内部经 ``MssScreencapper`` 归一化，
  **返回的就是 1920x1080 标准帧**，与 M7A 模板同一坐标系（尺度恒为 1.0）。
* 坐标语义：compat 拿到的、点下去的都当 **标准坐标 (0..1920, 0..1080)**；
  真实屏幕坐标只在我们这层出现一次。
* 键名映射：M7A 用 ``esc``/``space`` 这类写法，我们工程的 ``VK_CODE`` 用
  ``escape``/``spacebar``。差异集中收在 ``KEY_MAP`` 一处，避免散落。
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from . import log


# ---------------------------------------------------------------------------
# 键名映射：M7A 写法 → 我们工程 VK_CODE 支持的写法
# ---------------------------------------------------------------------------
#: ★ 2026-11-22 实机踩到：我们工程有**两套**键名约定，别混用。
#:
#: 前台（``KeyboardMouseController`` → **pynput**）：``get_keyboard_button()`` 先查
#: ``pynput.keyboard.Key.__members__``，成员名是 ``esc`` / ``enter`` / ``space``；
#: 传 ``escape`` 会退化成字符串再交给 pynput，直接抛 ``ValueError: 'escape'``
#: （实机日志：``key_down(escape) 失败: escape``，菜单完全打不开）。
#:
#: 后台（``backend_keyboard_mouse_contoller`` → **SendMessage + VK_CODE**）：
#: 表里写的是 ``escape`` / ``return`` / ``spacebar``。
KEY_MAP_FOREGROUND: dict[str, str] = {
    # 把各种写法都收敛到 pynput 的成员名
    "escape": "esc", "esc": "esc",
    "return": "enter", "enter": "enter",
    "spacebar": "space", "space": "space",
    "ctrl": "ctrl", "control": "ctrl",
    "shift": "shift", "alt": "alt", "tab": "tab",
    "backspace": "backspace", "delete": "delete",
}

KEY_MAP_BACKGROUND: dict[str, str] = {
    # 收敛到 VK_CODE 的键名
    "esc": "escape", "escape": "escape",
    "enter": "return", "return": "return",
    "space": "spacebar", "spacebar": "spacebar",
}

#: 兼容旧名字（有些地方还在用 map_key）
KEY_MAP = KEY_MAP_FOREGROUND


def map_key(key: str, background: bool = False) -> str:
    """把 M7A 的键名翻译成本工程当前输入通道认可的键名。

    :param background: True 表示走后台（SendMessage/VK_CODE），False 表示前台（pynput）
    """
    low = str(key).strip().lower()
    table = KEY_MAP_BACKGROUND if background else KEY_MAP_FOREGROUND
    mapped = table.get(low, low)
    # 单字符（a/w/s/d/f/数字）两种通道都通用，直接透传
    return mapped


class PcControllerInput:
    """compat ``auto._input`` 的替身：所有输入都转交给 ``PcControllerBase``。

    需要与 compat 自带 ``_InputSender`` 的**方法签名一致**（它被 auto 内部直接调用）：
        ``key_down(key)`` / ``key_up(key)`` / ``release_all_keys(why)`` /
        ``mouse_down(x=None, y=None)`` / ``mouse_up()`` / ``mouse_move(x, y)``
    """

    def __init__(self, controller, *, click_delay: float = 0.02):
        self.controller = controller
        self.click_delay = click_delay
        #: 记录调用，便于离线测试与排查（生产环境也会积累少量元数据，不存图）
        self.calls: list[tuple[str, object]] = []

    # -- 键盘 ---------------------------------------------------------
    def _ensure_foreground(self) -> None:
        """确保游戏窗口在前台。

        ★★ 2026-11-22 实机踩到：**鼠标点击有绝对坐标所以照常生效，但按键是发给
        当前前台窗口的**。DSH 会话窗口/终端在前台时，W/A/D/F 全打到了别的窗口上，
        游戏里角色一动不动 —— 而日志显示脚本"正常在按 W"。
        症状极像"按键被游戏吞掉/输入法拦截"，实际只是窗口没在前台。

        成本：``is_win_active()`` 是廉价的 Win32 查询；只有在真的不在前台时才
        调 ``active_window()``（会抢一次焦点），避免每帧都抢。
        """
        try:
            gw = getattr(self.controller, "game_win", None)
            if gw is None:
                return
            # 注意：本工程的 ``is_win_active`` 是 **property**（bool），不是方法 ✗
            # （第一版写成 callable(checker) and checker() ⇒ 永远走不到 return，
            #   结果每次按键都抢一次焦点 + sleep，循环被拖慢数倍。）
            state = getattr(gw, "is_win_active", None)
            active = state() if callable(state) else bool(state)
            if active:
                return
            self.controller.active_window()
            time.sleep(0.12)
        except Exception as exc:                # noqa: BLE001 - 抢焦点失败不应炸主流程
            log.debug("确保前台失败：%s", exc)

    def _map(self, key: str) -> str:
        """按当前输入通道选择键名约定（前台 pynput / 后台 VK_CODE）。"""
        return map_key(key, background=bool(getattr(self.controller, "background_mode", False)))

    #: 常用键 → (虚拟键码, 扫描码)。
    #: ★ 2026-11-29 20:0x 实测（关键）：`auto.press_key("esc")` **完全无效** ——
    #:   暂停面板开着时发 ESC，画面几乎不变（变化 9.18，只是动画）；同一时刻用**原始
    #:   SendInput** 发 ESC 立刻生效（变化 71.88）。所以桥接层键盘改走 SendInput，
    #:   controller.btn_press 只作兜底。（上一版探针把 INPUT 结构体写成 32 字节、应为 40，
    #:   导致 SendInput 返回 0，我一度误判成"键盘被系统拦"，这里已纠正。）
    _VK = {
        "esc": (0x1B, 0x01), "escape": (0x1B, 0x01),
        "w": (0x57, 0x11), "a": (0x41, 0x1E), "s": (0x53, 0x1F), "d": (0x44, 0x20),
        "f": (0x46, 0x21), "e": (0x45, 0x12), "q": (0x51, 0x10), "r": (0x52, 0x13),
        "tab": (0x09, 0x0F), "space": (0x20, 0x39), "shift": (0x10, 0x2A),
        "ctrl": (0x11, 0x1D), "alt": (0x12, 0x38), "enter": (0x0D, 0x1C),
        "1": (0x31, 0x02), "2": (0x32, 0x03), "3": (0x33, 0x04),
        "4": (0x34, 0x05), "5": (0x35, 0x06),
    }

    def _sendinput_key(self, name: str, up: bool) -> bool:
        """用 SendInput 发一次键按下/抬起（40 字节 INPUT，带扫描码）。"""
        import ctypes
        from ctypes import wintypes

        u = ctypes.WinDLL("user32", use_last_error=True)

        class _KI(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

        class _MI(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

        class _INPUT(ctypes.Structure):
            class _U(ctypes.Union):
                _fields_ = [("ki", _KI), ("mi", _MI)]

            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        vk_scan = self._VK.get(str(name).lower())
        if vk_scan is None:
            return False
        vk, sc = vk_scan
        flags = (0x0002 | 0x0008) if up else 0x0008        # KEYUP / SCANCODE
        inp = _INPUT(type=1)
        inp.ki = _KI(vk, sc, flags, 0, None)
        return bool(u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))

    def key_down(self, key: str) -> bool:
        self._ensure_foreground()
        k = self._map(key)
        self.calls.append(("key_down", k))
        try:
            if self._sendinput_key(key, up=False):      # 首选 SendInput（实测唯一有效）
                return True
            # btn_* 会按当前输入通道（键鼠/手柄）分发；不要直接摸 keyboard_controller，
            # 否则后台手柄模式下会漏发。
            self.controller.btn_press(k)
            return True
        except Exception as exc:            # noqa: BLE001 - 输入失败不应炸掉主流程
            log.error("key_down(%s) 失败: %s", k, exc)
            return False

    def key_up(self, key: str) -> bool:
        k = self._map(key)
        self.calls.append(("key_up", k))
        try:
            if self._sendinput_key(key, up=True):
                return True
            self.controller.btn_release(k)
            return True
        except Exception as exc:            # noqa: BLE001
            log.error("key_up(%s) 失败: %s", k, exc)
            return False

    def key_tap(self, key: str, wait_time: float = 0.0) -> bool:
        ok = self.key_down(key)
        time.sleep(max(0.01, wait_time))     # 太短游戏会吞键（实测 <10ms 常丢）
        return self.key_up(key) and ok

    def release_all_keys(self, why: str = "") -> None:
        """强杀/异常退出前清残留按键。

        为什么必须做（本机踩过）：脚本在 ``keyDown('w')`` 里被强杀 ⇒ 配对的 keyUp
        永不执行 ⇒ 游戏层面 W 一直按着，角色自己往前走。所以退出路径统一走这里。
        """
        self.calls.append(("release_all_keys", why))
        for attr in ("btn_controller", "keyboard_controller"):
            target = getattr(self.controller, attr, None)
            reset = getattr(target, "reset", None)
            if callable(reset):
                try:
                    reset()
                except Exception:           # noqa: BLE001
                    pass
        log.warning("已释放所有残留按键（原因：%s）", why or "未说明")

    # -- 鼠标 ---------------------------------------------------------
    def _move_to_standard(self, x: int, y: int) -> bool:
        """把标准坐标换成窗口坐标后移动光标。"""
        try:
            from one_dragon.base.geometry.point import Point
            pos = self.controller.game_win.game2win_pos(Point(int(x), int(y)))
            if pos is None:
                log.error("鼠标移动越界（非游戏窗口区域）: (%s, %s)", x, y)
                return False
            mouse = self._pynput_mouse()
            if mouse is None:
                return False
            mouse.position = (pos.x, pos.y)
            return True
        except Exception as exc:            # noqa: BLE001
            log.error("鼠标移动失败 (%s,%s): %s", x, y, exc)
            return False

    def _pynput_mouse(self):
        """取 pynput 的鼠标控制器（按下/抬起需要它，controller 只暴露 click）。"""
        try:
            from pynput import mouse as _mouse
            keyboard_ctl = getattr(self.controller, "keyboard_controller", None)
            if keyboard_ctl is not None and getattr(keyboard_ctl, "mouse", None) is not None:
                return keyboard_ctl.mouse
            if not hasattr(self, "_mouse_ctl"):
                self._mouse_ctl = _mouse.Controller()
            return self._mouse_ctl
        except Exception:                   # noqa: BLE001
            return None

    def mouse_move(self, x: int, y: int) -> bool:
        self.calls.append(("mouse_move", (x, y)))
        return self._move_to_standard(x, y)

    def mouse_down(self, x: Optional[int] = None, y: Optional[int] = None) -> bool:
        self._ensure_foreground()
        self.calls.append(("mouse_down", (x, y)))
        if x is not None and y is not None and not self._move_to_standard(x, y):
            return False
        mouse = self._pynput_mouse()
        if mouse is None:
            return False
        from pynput.mouse import Button
        try:
            mouse.press(Button.left)
            return True
        except Exception as exc:            # noqa: BLE001
            log.error("鼠标按下失败: %s", exc)
            return False

    def mouse_up(self) -> bool:
        self.calls.append(("mouse_up", None))
        mouse = self._pynput_mouse()
        if mouse is None:
            return False
        from pynput.mouse import Button
        try:
            mouse.release(Button.left)
            return True
        except Exception as exc:            # noqa: BLE001
            log.error("鼠标抬起失败: %s", exc)
            return False

    def click_standard(self, x: int, y: int, press_time: float = 0.0, alt: bool = False) -> bool:
        """在标准坐标上点击（走 controller.click，自动换算到真实屏幕）。"""
        self._ensure_foreground()
        self.calls.append(("click", (x, y)))
        try:
            from one_dragon.base.geometry.point import Point
            return bool(self.controller.click(Point(int(x), int(y)),
                                              press_time=press_time, pc_alt=alt))
        except Exception as exc:            # noqa: BLE001
            log.error("点击失败 (%s,%s): %s", x, y, exc)
            return False


# ---------------------------------------------------------------------------
# 帧提供者
# ---------------------------------------------------------------------------
def make_frame_provider(controller) -> Callable:
    """构造 ``Screenshot.set_frame_provider`` 需要的回调。

    契约（见 ``screenshot.py`` 顶部注释）::

        provider(title, crop) -> (PIL.Image, pos, scale)

    * ``crop`` 是 ``(x1, y1, x2, y2)`` 的**比例**（0~1），不是像素；
    * ``pos`` 用 4 元组 ``(left, top, width, height)``，与 M7A 一致；
    * ``scale`` 恒为 1.0 —— 因为 ``controller.get_screenshot()`` 返回的已经是
      1920x1080 标准帧，模板匹配不需要再缩放（这是 4K 能直通的关键）。

    ★ 2026-11-22 实机踩到（很隐蔽）：
      ``pos`` 的前两项**必须包含裁剪偏移**。compat 的 ``calculate_text_position()``
      是用 ``box + screenshot_pos[0:2]`` 把「截图坐标系」换算回「整帧坐标系」的；
      如果 ``pos`` 恒为 ``(0, 0, ...)``，那么**带 crop 的 OCR 结果会少掉偏移**：
      实测 ``crop=(0.62,0.55,0.95,0.95)`` 找「指南」返回 ``((129,188),(173,214))``，
      而真实位置是 ``((1318,782),(1362,806))`` ⇒ 点到了左上角标题上 ✗。
      所以这里返回 ``(px1, py1, full_w, full_h)``。
    """
    import numpy as np
    from PIL import Image

    def provider(title, crop=(0, 0, 1, 1)):
        # ★ 2026-11-29 16:5x 作者要求：**不要归一化到 1920，按原生 4K 取帧**（精度不丢）。
        #   OneDragon 的 get_screenshot() 会降到 1920×1080；这里优先用原生整窗截图，
        #   只有原生截图失败时才回退到 controller。
        # ★ 2026-11-29 16:1x 定案：**两条路分开**
        #   · OCR/文本类（auto.take_screenshot → get_single_line_text）走 controller 的
        #     1920×1080 归一化帧 —— 实测 4K 原生帧下阶段行 OCR 直接返回空字符串，
        #     整条状态机因此"看不见自己"（r78 卡在等阶段行 30 秒）。
        #   · 视觉/模板类走 runner._frame_grab → capture_native（4K 原生，精度不丢）。
        frame = controller.get_screenshot()
        if frame is None:
            # ★ 2026-11-29 16:5x 兜底：OneDragon 的 get_screenshot() 有时返回 None
            #   （实测：同标题有 4 个 Unity 窗口时它绑到了取不到画面的那个，
            #     is_game_window_ready 仍 True ⇒ 症状是"能识别、但截图报未找到游戏窗口"）。
            #   这里直接用 compat 自己的 mss 抓取兜住，避免整条流程因为窗口绑定而瘫掉。
            try:
                from .screenshot import Screenshot

                saved = Screenshot._frame_provider
                Screenshot._frame_provider = None
                try:
                    res = Screenshot.take_screenshot(title, crop=(0, 0, 1, 1))
                finally:
                    Screenshot._frame_provider = saved
                if res:
                    img = res[0]
                    # 注意：不要在这里 import numpy —— 会让 np 变成局部名，
                    # 函数后面用到 np 的地方直接 UnboundLocalError（刚踩过）。
                    frame_bgr = np.asarray(img)[:, :, ::-1]
                    log.debug("controller.get_screenshot() 为空 ⇒ 用 mss 兜底抓到 %s", frame_bgr.shape)
                    frame = frame_bgr
            except Exception as exc:         # noqa: BLE001
                log.debug("mss 兜底失败：%s", exc)
        if frame is None:
            return None
        if not isinstance(frame, np.ndarray):
            return None
        height, width = frame.shape[:2]
        full_size = (width, height)

        x1, y1, x2, y2 = _normalize_crop(crop)
        px1, py1 = int(x1 * width), int(y1 * height)
        px2, py2 = max(px1 + 1, int(x2 * width)), max(py1 + 1, int(y2 * height))
        sub = frame[py1:py2, px1:px2]

        # controller 给的是 BGR（cv2），M7A 的 auto.screenshot 是 PIL RGB
        rgb = sub[:, :, ::-1]

        # ★★ 2026-11-22 实机第二个连锁坑：compat 的 take_screenshot() 用
        #    ``_frame_full_width = screenshot_pos[2] / crop[2]`` 反推整帧宽度。
        #    我们的 pos[2] 已经是**整帧宽**（为的是让 OCR 的裁剪偏移能加上去），
        #    于是 1920 / 0.0354 ≈ 54237 ⇒ 尺度算成 28 倍 ⇒ 模板被放大到离谱 ⇒
        #    匹配分数明明 0.986 却返回 None（"在局内却判不出局内"就是这么来的）。
        #    解法：顺手把整帧尺寸登记给 Screenshot.last_full_size，让 compat 走那条分支。
        try:
            from .screenshot import Screenshot
            Screenshot.last_full_size = (full_size[0], full_size[1])
        except Exception:                    # noqa: BLE001
            pass

        return (Image.fromarray(np.ascontiguousarray(rgb)),
                (px1, py1, full_size[0], full_size[1]), 1.0)

    return provider


def _normalize_crop(crop) -> tuple[float, float, float, float]:
    """把 M7A 的 crop 归一化成 ``(x1, y1, x2, y2)`` 比例。

    ★★ 2026-11-22 实机踩了大坑：M7A 的 crop 语义是 **(x, y, 宽, 高)**，
       不是 (x1, y1, x2, y2)！最初这里按"角点"解释，于是
       ``check_title()`` 的 ``(96/1920, 63/1080, 142/1920, 34/1080)``
       被算成 ``x: 0.05→0.074, y: 0.058→0.031`` —— **高度为负**，只截到 1 像素，
       标题 OCR 永远读不到 ⇒ 移植版 loop 在「选择一张面具」界面上完全不动手 ✗。
       实机症状就是"画面停住、日志没动静"，极难定位。

    像素写法（如 ``(33, 52, 68, 60)``）也按 (x, y, w, h) 处理，除以 1920x1080。
    """
    if not crop:
        return (0.0, 0.0, 1.0, 1.0)
    try:
        x, y, w, h = [float(v) for v in crop]
    except Exception:                       # noqa: BLE001
        return (0.0, 0.0, 1.0, 1.0)

    # 宽/高 > 1 或 x/y > 1 ⇒ 像素单位
    if max(abs(x), abs(y), abs(w), abs(h)) > 1.0:
        x, y, w, h = x / 1920.0, y / 1080.0, w / 1920.0, h / 1080.0

    x1, y1 = max(0.0, x), max(0.0, y)
    x2, y2 = min(1.0, x + abs(w)), min(1.0, y + abs(h))
    if x2 <= x1 or y2 <= y1:                # 非法/退化 ⇒ 整帧（宁可贵一点也别读空）
        return (0.0, 0.0, 1.0, 1.0)
    return (x1, y1, x2, y2)


# ---------------------------------------------------------------------------
# 安装 / 卸载
# ---------------------------------------------------------------------------
_INSTALLED: dict[str, object] = {}


def install_bridge(controller, *, frame_provider: bool = True, input_backend: bool = True) -> dict:
    """把 compat 层接到我们的 controller 上。

    :param controller: ``PcControllerBase`` 实例（``ctx.controller``）
    :return: 安装了哪些东西的摘要（便于日志/自检）
    """
    from . import auto
    from .screenshot import Screenshot

    summary = {"frame_provider": False, "input_backend": False}

    if frame_provider:
        Screenshot.set_frame_provider(make_frame_provider(controller))
        _INSTALLED["frame_provider"] = True
        summary["frame_provider"] = True

    if input_backend:
        backend = PcControllerInput(controller)
        auto._input = backend                 # 与 compat 自带实现同签名
        _INSTALLED["input"] = backend
        summary["input_backend"] = True

    log.info("m7a_compat 已接上 OneDragon 控制器：%s", summary)
    return summary


def uninstall_bridge() -> None:
    """还原（测试/切换控制器时用）。"""
    from .screenshot import Screenshot
    Screenshot.set_frame_provider(None)
    _INSTALLED.clear()


def current_input() -> Optional[PcControllerInput]:
    """当前安装的输入后端（没装返回 None）。"""
    backend = _INSTALLED.get("input")
    return backend if isinstance(backend, PcControllerInput) else None
