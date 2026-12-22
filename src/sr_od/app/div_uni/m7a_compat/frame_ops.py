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

import os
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
    pyautogui.moveTo(max(1, x - 120), max(1, y - 100), duration=0.3)
    pyautogui.moveTo(x, y, duration=hover)
    time.sleep(settle)
    _sendinput_left_click()
    # ★ 2026-12-16（作者「A」）：P1 观测快照的作废钩子 —— 这里走 pyautogui（不是 runner 的动作原语），
    #   原来**没通知** ⇒ 一步内点完卡/确认后 `detect_state()` 读到的还是**点之前**的缓存帧
    #   ⇒ `_left_choice` 永远看到 choice ⇒ 三条路径全"无效" ⇒ BLOCKED_NO_SELECTION
    #   （实机 14:53 / 14:59 / 15:03 三次都这样；下一步 `_obs_begin()` 清缓存后才看到已是选站）。
    try:
        from sr_od.app.div_uni.m7a_compat import automation as _automation
        _automation._notify_action()
    except Exception:                     # noqa: BLE001
        pass
    return None
