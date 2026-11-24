#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""snap_frames —— 按**客户区**精确截帧（1920x1080 标准帧），供离线问诊/复盘。

为什么单独写一个
----------------
之前用于留帧的临时脚本用的是 ``GetWindowRect``（**整个窗口**，含标题栏和边框），
再整体缩放到 1920x1080 ⇒ 内容被非等比压缩、且整体偏移几十像素。
结果：拿这些帧跑模板裁剪（stage/门/F 提示）分数永远对不上，
和 ``tools/m7a_oracle.py`` 的结论也无法逐像素对照（2026-11-24 09:35 踩到）。

本工具用 ``GetClientRect`` + ``ClientToScreen`` 取出**客户区**，再缩放到 1920x1080，
与游戏内标准帧一致 —— 这样：
  * 可以直接喂给 ``tools/m7a_oracle.py`` 问"三月七助手会怎么看这帧"；
  * 模板分数与实机判断可比。

用法::

    python tools\\snap_frames.py --once                     # 抓一张（debug/snap/now.png）
    python tools\\snap_frames.py --count 300 --interval 2   # 连续抓（默认 2 秒一张）

"""

from __future__ import annotations

import sys as _sys

_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ★ 必须 DPI 感知：不做的话在 200% 缩放下 GetClientRect 返回**逻辑**像素(1920x1080)，
#   于是按逻辑坐标去截 4K 屏幕 ⇒ 抓到错误区域、内容非等比，模板分数全错
#   （2026-11-24 22:33 就是被这个坑带偏，误判成"4K 模板失效"）。
import ctypes as _ctypes
_ctypes.windll.user32.SetProcessDPIAware()

import argparse
import os
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
GAME_TITLE = "崩坏：星穹铁道"
STD_W, STD_H = 1920, 1080


def find_window() -> int:
    import win32gui

    found = []

    def cb(h, _):
        try:
            if win32gui.IsWindowVisible(h) and GAME_TITLE in win32gui.GetWindowText(h):
                found.append(h)
        except Exception:                              # noqa: BLE001
            pass

    win32gui.EnumWindows(cb, None)
    return found[0] if found else 0


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    """返回客户区在屏幕上的 (left, top, width, height)。"""
    import win32gui

    _l, _t, r, b = win32gui.GetClientRect(hwnd)
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    return left, top, r - _l, b - _t


def grab(hwnd: int, resize: bool = True):
    import cv2
    import mss
    import numpy as np

    left, top, width, height = client_rect(hwnd)
    with mss.mss() as sct:
        img = np.array(sct.grab({"left": left, "top": top, "width": width, "height": height}))[:, :, :3]
    if resize and (width != STD_W or height != STD_H):
        img = cv2.resize(img, (STD_W, STD_H), interpolation=cv2.INTER_AREA)
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description="按客户区精确截帧（标准 1920x1080）")
    ap.add_argument("--out", default=str(PROJECT / "debug" / "snap"), help="输出目录")
    ap.add_argument("--once", action="store_true", help="只抓一张")
    ap.add_argument("--count", type=int, default=150, help="连续抓多少张")
    ap.add_argument("--interval", type=float, default=2.0, help="间隔秒")
    ap.add_argument("--keep", action="store_true", help="保留旧帧（默认先清空目录）")
    args = ap.parse_args()

    try:
        import win32gui  # noqa: F401
    except Exception:
        print("✗ 需要 pywin32（win32gui）：请在项目 .venv 里运行")
        return 2

    import cv2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not args.keep:
        for f in out.glob("s_*.png"):
            try:
                f.unlink()
            except OSError:
                pass

    hwnd = find_window()
    if not hwnd:
        print("✗ 没有游戏窗口")
        return 3
    left, top, width, height = client_rect(hwnd)
    print(f"窗口 hwnd={hwnd} 客户区=({left},{top}) {width}x{height} ⇒ 标准帧 {STD_W}x{STD_H}")

    if args.once:
        img = grab(hwnd)
        path = out / "now.png"
        cv2.imwrite(str(path), img)
        print(f"已保存 {path}")
        return 0

    n = 0
    for _ in range(args.count):
        if not find_window():
            print("游戏窗口消失，停止")
            break
        try:
            img = grab(hwnd)
        except Exception as exc:                       # noqa: BLE001
            print(f"抓帧失败：{exc}")
            time.sleep(args.interval)
            continue
        cv2.imwrite(str(out / f"s_{n:04d}.png"), img)
        n += 1
        time.sleep(args.interval)
    print(f"完成，共 {n} 张 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
