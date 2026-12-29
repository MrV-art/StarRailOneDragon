# -*- coding: utf-8 -*-
"""帧 / OCR 原语 —— **唯一实现**（G6-1：2026-12-16 从 ``div_uni_auto.py`` 搬出）

为什么搬
--------
新路径（``m7a_port/ui_flow.py`` / ``ui_locate.py`` / ``ui_icons.py`` / ``badges.py``）
为了这几个函数一直延迟 import ``div_uni_auto``（7000 行的旧模块）⇒ 旧模块永远退不掉
（G6 的目标是让它 0 引用后删除）。现在定义只在本文件：

* 新路径直接 ``from sr_od.app.div_uni.m7a_compat import frame_ops``；
* 旧路径 ``div_uni_auto`` 里 re-export 同名（``screenshot`` / ``ocr_items`` / ``_texts`` /
  ``ocr_find`` / ``click_phys`` / ``get_ocr``），旧代码与旧测试照旧。

行为逐行照搬（2026-12-16 原文）：截图为 **物理分辨率**（3840x2160 BGR，pyautogui）；
``ocr_items`` 返回的 cx/cy 是 **OCR 输入帧的像素坐标**（4K 帧即 4K 像素，不乘 2）；
``click_phys`` 吃物理坐标。

两个钩子（避免反向 import）：
* ``beat_hook`` —— ``ocr_find`` 每次尝试前调之。旧路径 = ``div_uni_auto.beat``（看门狗心跳）；
  新路径没有看门狗，保持 None（空操作）。
* ``state_probe`` —— ``click_phys(guard_world=True)`` 的守卫用。旧路径 = ``div_uni_auto.detect_state``；
  新路径的调用都不传 guard_world（默认 False），所以 None 也不影响。
"""
from __future__ import annotations

import math
import os
import random
import sys
import threading
import time

import pyautogui

pyautogui.FAILSAFE = False      # 同 div_uni_auto：关掉"鼠标到角落就抛异常"的保护（2026-11-07 实测会误触）

from sr_od.app.div_uni.m7a_compat.log import log  # noqa: E402

#: 旧路径的看门狗心跳（``div_uni_auto.beat``）；新路径不设 ⇒ None
beat_hook = None
#: click_phys(guard_world=True) 用的状态探测（``div_uni_auto.detect_state``）；新路径不设 ⇒ None
state_probe = None

_SHOT_LOCK = threading.Lock()
_OCR = None


def get_ocr():
    """懒加载一条龙自带的 PP-OCRv5（项目里有现成模型 ✓）。"""
    global _OCR
    if _OCR is not None:
        return _OCR
    from sr_od.app.div_uni.m7a_compat import paths as _paths

    root = str(_paths.REPO_ROOT)
    src_dir = os.path.join(root, "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    base = os.path.join(root, "assets", "models", "onnx_ocr", "ppocrv5")
    from onnxocr.onnx_paddleocr import ONNXPaddleOcr

    _OCR = ONNXPaddleOcr(
        det_model_dir=os.path.join(base, "det.onnx"),
        rec_model_dir=os.path.join(base, "rec.onnx"),
        cls_model_dir=os.path.join(base, "cls.onnx"),
        rec_char_dict_path=os.path.join(base, "ppocrv5_dict.txt"),
        use_gpu=False,
        use_angle_cls=False,
    )
    return _OCR


def ocr_items(img=None):
    """把屏幕（或传入的帧）OCR 一遍，返回 [(text, score, cx, cy), ...]（像素坐标，来自该帧）。"""
    import numpy as np

    if img is None:
        img = np.array(pyautogui.screenshot())[:, :, ::-1]     # RGB->BGR
    res = get_ocr().ocr(img)
    out = []
    if isinstance(res, list) and res and isinstance(res[0], list):
        for item in res[0]:
            try:
                box, (txt, score) = item[0], item[1]
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                out.append((txt, float(score), sum(xs) / len(xs), sum(ys) / len(ys)))
            except Exception:
                continue
    return out


def _texts(items, min_score=0.55):
    return [t.strip() for t, s, _, _ in items if s >= min_score and t.strip()]


def ocr_find(text, must_contain=True, min_score=0.6, tries=10, interval=1.2):
    """在屏幕上找文字，返回**物理**坐标 (x, y) 或 None。"""
    for _k in range(tries):
        if beat_hook is not None:
            try:
                beat_hook("ocr_find")
            except Exception:                     # noqa: BLE001
                pass
        for txt, score, cx, cy in ocr_items():
            if score < min_score:
                continue
            hit = (text in txt) if must_contain else (txt.strip() == text)
            if hit:
                # ★ 不乘 2 ✓ —— pyautogui.screenshot() 给的就是物理分辨率（3840x2160）✓
                return int(cx), int(cy)
        time.sleep(interval)
    return None


def screenshot():
    """物理分辨率截图（3840x2160，BGR）。

    ★ 2026-11-10 多线程：pyautogui 的截图**不是线程安全的**，
      检测线程和主线程都会截图，所以这里加锁串行（单次 ~75ms，可接受）。
    """
    import numpy as np

    with _SHOT_LOCK:
        return np.array(pyautogui.screenshot())[:, :, ::-1]


def _sendinput_left_click(hold: float = 0.06) -> bool:
    """**SendInput** 左键单击（按下 → 停 hold 秒 → 抬起），在当前光标处。

    ★ 2026-12-22（作者实机：选祝福页鼠标在「确认」上点了多次没反应）：
      `pyautogui.click()` 在 Windows 上走的是 **mouse_event**，而且 down/up 紧挨着、
      没有按住时长。仓库早有结论（automation.py 头注释 / workbench「游戏自动化-转视角与输入注入.md」）：
      **星铁会吞掉 mouse_event 合成的点击**，必须用 SendInput。
      这里跟 `runner._send_click_norm` 同一套通道：SendInput 按下 → 0.06s → 抬起。
    """
    import ctypes
    from ctypes import wintypes

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", _MI), ("ki", _KI)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
    except Exception as exc:                    # noqa: BLE001
        log.debug("SendInput 不可用：%s", exc)
        return False
    for flags in (0x0002, 0x0004):              # LEFTDOWN → LEFTUP
        inp = _INPUT(type=0)
        inp.mi = _MI(0, 0, 0, flags, 0, None)
        sent = u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        if sent != 1:
            log.warning("click_phys：SendInput 只发出 %s/1 个鼠标事件（错误码 %s）",
                        sent, ctypes.get_last_error())
            return False
        if flags == 0x0002:
            time.sleep(hold)
    return True


# ── ★ 2026-12-29（作者 A）：输入通道补 Raw Input 感知 ──────────────────────────────────
#   由来（12-29 15:04–15:11 选择祝福页：白边 0.84 + 确认键亮 V=173，点 17 次画面毫无变化，
#   15:11:37 同一次点击突然生效；12-28 手动也同型）。联网查到（Simulated_Scepter PR #450 /
#   dsh-computer-use-rawinput）：**Unity 用 Raw Input 追踪指针，`SetCursorPos`（pyautogui.moveTo）
#   不算"光标动过"** —— 只 SetCursorPos 再 SendInput 点，游戏可能仍以为指针在旧位置。
#   修法（同一批外部实践）：移动也用 SendInput 绝对移动（MOVE|ABSOLUTE|VIRTUALDESK，归一化到
#   虚拟桌面 0..65535）；顺序 = 绝对移动 → SetCursorPos 兜底 → 零位移相对移动（末次位置对齐）
#   → down 0.06s → up。另外 click_phys 原来**没做 _ensure_foreground**（runner._send_click_norm 有），
#   这里补上；每次点击把 (x/y/前台/SendInput 返回值) 写进 `_LAST_ACTION_DETAIL`，evidence 的
#   `input` 记录会带上 → 下次能区分"没送到"还是"送到了游戏不认"。
_LAST_ACTION_DETAIL: dict = {}
#: 上一次点击的时间戳（用于记录两次点击的间隔 gap —— 2026-12-29 取证：流程内 vs 手动）
_LAST_CLICK_TS: float = 0.0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000


def _send_mouse_input(dx: int, dy: int, flags: int) -> int:
    """发一个 SendInput 鼠标事件（返回 SendInput 返回值：1=成功，0=被拒）。"""
    import ctypes
    from ctypes import wintypes

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", _MI), ("ki", _KI)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
    except Exception as exc:                    # noqa: BLE001
        log.debug("SendInput 不可用：%s", exc)
        return 0
    inp = _INPUT(type=0)
    inp.mi = _MI(int(dx), int(dy), 0, int(flags), 0, None)
    return int(u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))


def _norm_abs(x: int, y: int, vx: int, vy: int, vw: int, vh: int) -> tuple:
    """屏幕坐标 → SendInput 绝对坐标（虚拟桌面归一化 0..65535）。纯函数（可单测）。"""
    nx = int(round((x - vx) * 65535.0 / max(1, vw - 1)))
    ny = int(round((y - vy) * 65535.0 / max(1, vh - 1)))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def _sendinput_move_abs(x: int, y: int) -> int:
    """SendInput 绝对移动（Raw Input 能收到）—— 归一化到虚拟桌面 0..65535。"""
    import ctypes

    u = ctypes.windll.user32
    vx = int(u.GetSystemMetrics(76))      # SM_XVIRTUALSCREEN
    vy = int(u.GetSystemMetrics(77))      # SM_YVIRTUALSCREEN
    vw = max(1, int(u.GetSystemMetrics(78)))   # SM_CXVIRTUALSCREEN
    vh = max(1, int(u.GetSystemMetrics(79)))   # SM_CYVIRTUALSCREEN
    nx, ny = _norm_abs(int(x), int(y), vx, vy, vw, vh)
    return _send_mouse_input(nx, ny, _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK)


def _game_window_hwnd() -> int:
    """游戏窗口 hwnd（复用 frame_source.game_hwnd：同标题挑客户区最大那个）。"""
    try:
        from sr_od.app.div_uni.m7a_port import frame_source as _fs

        return int(_fs.game_hwnd() or 0)
    except Exception:                      # noqa: BLE001
        return 0


def _ensure_foreground() -> bool:
    """确保游戏窗口在前台（发输入前必须过这一关；与 runner._ensure_foreground 同款）。

    ★ 2026-11-29 根因：游戏不在前台时 SendInput 全发给了别的窗口（截图不受影响 ⇒ 很难发现）。
      `click_phys` 原来没做这一步，与 runner._send_click_norm 不一致 —— 这里补上。
    """
    import ctypes

    u = ctypes.windll.user32
    hwnd = _game_window_hwnd()
    if not hwnd:
        return False
    if u.GetForegroundWindow() == hwnd:
        return True
    try:
        u.ShowWindow(hwnd, 9)          # SW_RESTORE
        u.keybd_event(0x12, 0, 0, 0)   # 合成 ALT，绕过前台锁
        u.SetForegroundWindow(hwnd)
        u.keybd_event(0x12, 0, 2, 0)
        for _ in range(10):
            if u.GetForegroundWindow() == hwnd:
                log.info("click_phys：已把游戏窗口切回前台")
                return True
            u.SetForegroundWindow(hwnd)
            time.sleep(0.05)
    except Exception as exc:               # noqa: BLE001
        log.debug("click_phys 前台切换异常：%s", exc)
    ok = u.GetForegroundWindow() == hwnd
    if not ok:
        log.warning("click_phys：前台切换失败（游戏窗口不是前台，输入可能无效）")
    return bool(ok)


def _cursor_pos():
    """当前光标屏幕坐标（读不到返回 None）。"""
    import ctypes
    from ctypes import wintypes

    try:
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:                      # noqa: BLE001
        pass
    return None


def _human_move_path(x0, y0, x1, y1, rng=None, tick=(0.005, 0.012)):
    """WindMouse 式**拟人鼠标轨迹**（原创实现；思路参考 Ben Land 2021-04-25 公开描述）。

    ★ 2026-12-29（作者 B）：合成点击「瞬移 + 固定间隔」在星铁选择页上间歇性被吞
      （同点连点多次无效、过几分钟又生效）⇒ 改成拟人化：多步曲线 + 随机步长/间隔。
      模型：光标受「指向目标的引力」+「平滑变化的随机风」；离目标远时风持续扰动（曲线），
      接近目标后风与最大步长衰减（减速）。
      参考：https://ben.land/post/2021/04/25/windmouse-human-mouse-movement/
    返回 [(px, py, dt), ...]：每个点的目标像素坐标与到该点前的等待秒数；最后一点 = (x1, y1)。
    """
    if rng is None:
        rng = random.Random()
    px, py = float(x0), float(y0)
    dist0 = math.hypot(float(x1) - px, float(y1) - py)
    if dist0 < 2.0:
        return [(int(x1), int(y1), rng.uniform(*tick))]
    scale = max(1.0, dist0 / 400.0)
    g = 9.0
    w_mag = 3.0 * min(scale, 4.0)
    m_max = 10.0 + 6.0 * min(scale, 6.0)     # 每步最大像素（随距离放大）
    d_zero = 12.0 * min(scale, 3.0)          # 进入减速区的距离
    vx = vy = wx = wy = 0.0
    pts = []
    guard = 0
    while guard < 4000:
        guard += 1
        dist = math.hypot(float(x1) - px, float(y1) - py)
        if dist < 1.0:
            break
        if dist >= d_zero:
            wx = wx / math.sqrt(3.0) + rng.uniform(-w_mag, w_mag) / math.sqrt(5.0)
            wy = wy / math.sqrt(3.0) + rng.uniform(-w_mag, w_mag) / math.sqrt(5.0)
        else:
            wx /= math.sqrt(3.0)
            wy /= math.sqrt(3.0)
            m_max = max(3.0, m_max / math.sqrt(5.0))
        vx += wx + g * (float(x1) - px) / dist
        vy += wy + g * (float(y1) - py) / dist
        v = math.hypot(vx, vy)
        if v > m_max:
            clip = m_max * rng.uniform(0.5, 1.0)
            vx = vx / v * clip
            vy = vy / v * clip
        px += vx
        py += vy
        ix, iy = int(round(px)), int(round(py))
        if pts and pts[-1][0] == ix and pts[-1][1] == iy:
            continue
        pts.append((ix, iy, rng.uniform(*tick)))
    pts.append((int(x1), int(y1), rng.uniform(*tick)))
    return pts


def click_phys(x, y, hover=0.5, settle=0.5, guard_world=False):
    """平滑移动到物理坐标再点 ✓（一次性 SetCursorPos 会被吞 ✗）。

    ★ 2026-12-22：点击本身改走 **SendInput 按下→0.06s→抬起**（`_sendinput_left_click`）——
      原来 `pyautogui.click()` 是 mouse_event、无按住时长 ⇒ 星铁会吞（run56 20:44–20:46
      选择祝福页「确认」连点 6 次无效、点卡 3 次没选中）。移动仍用 pyautogui.moveTo（SetCursorPos）。

    ★★★ 2026-11-15 作者：「你为什么会点鼠标左键呢」
    星铁世界里左键 = **攻击/位移**，而脚本有十几处"OCR 失败就点固定坐标"的兜底，
    一旦落在大世界画面上，角色就会自己跑或打空气 ✗
    ⇒ 这里统一守卫：当前是 `in_area`（世界画面）时**拒绝点击**；
       确实需要点世界时调用方显式传 `guard_world=True`。
    """
    from sr_od.app.div_uni.m7a_compat import automation as _auto_in
    with _auto_in._INPUT_LOCK:      # ★ 2026-12-29（优化 3）：全局输入锁 —— 同一时刻只有一条输入路径
        global _LAST_CLICK_TS
        # 只有**盲点兜底**那几处才传 guard_world=True（世界画面里点固定坐标会把角色打跑）
        if guard_world and state_probe is not None:
            try:
                _st = state_probe(verbose=False)[0]
            except Exception:                         # noqa: BLE001
                _st = None
            if _st == "in_area":
                log.info("      · [点击守卫] 世界画面 + 盲点坐标 ⇒ 拒绝点击 (%d,%d)", int(x), int(y))
                return False
        sw, sh = pyautogui.size()
        x = max(1, min(int(x), sw - 2))
        y = max(1, min(int(y), sh - 2))
        # ★ 2026-12-29（作者 A）：点击前确认游戏在前台（与 runner._send_click_norm 一致）
        fg_ok = _ensure_foreground()
        # ★ 2026-12-29（作者 B）：**拟人化**移动 —— 先读当前光标位，再沿 WindMouse 式曲线多步走
        #   （步长/间隔随机）；最后一步精确收束到 (x, y)（再 SetCursorPos 兜底 + 零位移相对移动）。
        rng = random.Random()
        mv_ok = True
        path_n = 0
        cur = _cursor_pos()
        if cur is not None:
            for px, py, dt in _human_move_path(cur[0], cur[1], x, y, rng=rng):
                px = max(1, min(int(px), sw - 2))     # 轨迹可能略微过冲，夹回屏幕内
                py = max(1, min(int(py), sh - 2))
                if not _sendinput_move_abs(int(px), int(py)):
                    mv_ok = False
                path_n += 1
                time.sleep(dt)
        if path_n == 0:
            mv_ok = bool(_sendinput_move_abs(x, y)) and mv_ok
        # ★ 2026-12-29（优化 1，作者）：**点击前等待大幅缩短** —— 原来 hover 默认 0.5 + 调用方普遍
        #   settle=1.2~1.8 ⇒ 点前停 1.7~2.3s（足够别人把光标挪走：21:22 before_screenshot 事故）。
        #   现在点击前只留 ≤0.15s 的悬停（hover 上限 0.15，仍带抖动）；settle 的等待挪到**点击之后**（函数尾）。
        time.sleep(min(max(0.0, float(hover)), 0.15) * rng.uniform(0.75, 1.25))
        try:
            pyautogui.moveTo(x, y)            # SetCursorPos 兜底（OS 光标位置）
        except Exception:                     # noqa: BLE001
            pass
        # 零位移相对移动：让 Raw Input 的"末次位置"对齐（dsh-computer-use-rawinput 的顺序）
        _send_mouse_input(0, 0, _MOUSEEVENTF_MOVE)
        hold = rng.uniform(0.04, 0.09)
        # ★ 2026-12-29（作者 C = A+B）：**点击前光标校验 + 立刻补移** ——
        #   一条龙自己的截图钩子（sr_pc_controller.before_screenshot → mouse_move(30,1030) = 物理 (60,2060)）
        #   会在我们的 hover/settle 等待窗口里把光标挪走 ⇒ 点击落在 (60,2060) 空点（21:22 栈追踪实锤）。
        #   这里读真光标：不在目标 ⇒ 立刻 SendInput 绝对移动到目标再点（不睡，避免又被挪）。
        cur2 = _cursor_pos()
        _re_pin = 0
        while cur2 is not None and _re_pin < 3 and (abs(cur2[0] - x) > 1 or abs(cur2[1] - y) > 1):
            _re_pin += 1
            log.warning("click_phys：光标被挪到 %s（不是目标 %d,%d）⇒ 立刻补移（第 %d 次）",
                        cur2, int(x), int(y), _re_pin)
            _sendinput_move_abs(int(x), int(y))
            try:
                pyautogui.moveTo(x, y)
            except Exception:                     # noqa: BLE001
                pass
            _send_mouse_input(0, 0, _MOUSEEVENTF_MOVE)
            time.sleep(0.02)
            cur2 = _cursor_pos()
        # ★ 2026-12-29（作者 B）：点击瞬间取证 —— 光标实际位置 / 前台是不是游戏 / 距上次点击的间隔
        try:
            import ctypes as _ct
            _fg2 = bool(_ct.windll.user32.GetForegroundWindow() == _game_window_hwnd())
        except Exception:                     # noqa: BLE001
            _fg2 = False
        _gap = round(time.time() - _LAST_CLICK_TS, 2) if _LAST_CLICK_TS else None
        click_ok = bool(_sendinput_left_click(hold=hold))
        _LAST_CLICK_TS = time.time()
        _LAST_ACTION_DETAIL.clear()
        _LAST_ACTION_DETAIL.update({
            "x": int(x), "y": int(y), "fg": bool(fg_ok),
            "mv": bool(mv_ok), "click_ok": bool(click_ok),
            "path": int(path_n), "hold": round(float(hold), 3),
            "cur": [int(cur2[0]), int(cur2[1])] if cur2 else None,
            "fg2": bool(_fg2), "gap": _gap, "re_pin": int(_re_pin),
        })
        log.info("[点击] (%d,%d) cur=%s fg2=%s gap=%s path=%d hold=%.3f re_pin=%d",
                 int(x), int(y), cur2, _fg2, _gap, int(path_n), float(hold), int(_re_pin))
        # ★ 2026-12-16（作者「A」）：P1 观测快照的作废钩子 —— 这里走 pyautogui（不是 runner 的动作原语），
        #   原来**没通知** ⇒ 一步内点完卡/确认后 `detect_state()` 读到的还是**点之前**的缓存帧
        #   ⇒ `_left_choice` 永远看到 choice ⇒ 三条路径全"无效" ⇒ BLOCKED_NO_SELECTION
        #   （实机 14:53 / 14:59 / 15:03 三次都这样；下一步 `_obs_begin()` 清缓存后才看到已是选站）。
        try:
            from sr_od.app.div_uni.m7a_compat import automation as _automation
            _automation._notify_action()
        except Exception:                     # noqa: BLE001
            pass
        # ★ 2026-12-29（优化 1，作者）：settle 的等待挪到**点击之后**（原来在点击前睡；语义不变：
        #   调用方拿到返回时已经等过 settle）。
        if settle and settle > 0:
            time.sleep(max(0.0, float(settle) * rng.uniform(0.8, 1.2)))
        return None
