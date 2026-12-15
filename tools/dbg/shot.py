# -*- coding: utf-8 -*-
"""诊断用抓图入口（**唯一**，别再自己写 ImageGrab.grab(bbox=...)）。

2026-12-15 事故：4K 屏（3840×2160）上我写了
    ImageGrab.grab(bbox=(0, 0, 1920, 1080))
把它当成整屏 ⇒ 实际只是**左上 1/4** ⇒ 看到的面板"被放大/没有提示字"。

两个坐标系（别混）：
  · 物理帧    3840×2160（4K）      ← `runner._frame_grab()` / 本文件 `grab_4k()`
  · 标准坐标  1920×1080（OneDragon）← `auto.screenshot` / `grab_1080()`

用法：
    python tools/dbg/shot.py                  # 抓 4K 物理帧，打印尺寸并存到 debug/shots/live_4k.png
    python tools/dbg/shot.py --std            # 抓 1920 标准（OneDragon 空间）
    python tools/dbg/shot.py --full           # 抓整个虚拟桌面（不传 bbox）
"""
from __future__ import annotations

import argparse
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

PHYS_4K = (2160, 3840)
STD_1080 = (1080, 1920)


def _check(img, want, what: str):
    """尺寸断言 —— 不符就抛（并打印实际尺寸），绝不静默继续。"""
    got = tuple(img.shape[:2])
    if got != want:
        raise AssertionError(
            "%s 尺寸不对：得到 %s，应为 %s（物理帧 3840×2160 / 标准 1920×1080）"
            " —— 你是不是写死了 bbox 或者抓了别的通道？" % (what, got, want))
    print("[shot] %s = %d×%d ✓" % (what, got[1], got[0]), flush=True)
    return img


def grab_4k():
    """**物理 4K 帧**（项目自己的抓帧器，同一个 `runner._frame_grab`）。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    img = R._frame_grab()
    if img is None:
        raise RuntimeError("抓帧失败：_frame_grab() 返回 None")
    return _check(img, PHYS_4K, "4K 物理帧")


def grab_1080():
    """**OneDragon 标准 1920×1080**（`auto.screenshot`，screen_utils 的坐标空间）。"""
    from sr_od.app.div_uni.m7a_compat import auto

    auto.take_screenshot()
    pil = auto.screenshot
    if pil is None:
        raise RuntimeError("抓帧失败：auto.screenshot 为空")
    import numpy as np

    return _check(np.asarray(pil), STD_1080, "标准 1080 帧")


def grab_full():
    """**整个虚拟桌面**（`all_screens=True`，**不传 bbox**）。

    返回 PIL Image（尺寸 = 实际屏幕，4K 屏就是 3840×2160）。
    """
    from PIL import ImageGrab

    img = ImageGrab.grab(all_screens=True)
    print("[shot] 整屏 = %d×%d ✓" % img.size, flush=True)
    return img


def save(img, name: str) -> str:
    """存到 debug/shots/<name>，并**打印尺寸**（看图的结论必须附带尺寸）。"""
    out_dir = os.path.join(REPO, "debug", "shots")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    if hasattr(img, "shape"):
        import cv2

        cv2.imencode(os.path.splitext(name)[1] or ".png", img)[1].tofile(path)
        print("[shot] 已存 %s（%d×%d）" % (path, img.shape[1], img.shape[0]), flush=True)
    else:
        img.save(path)
        print("[shot] 已存 %s（%s）" % (path, img.size), flush=True)
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--std", action="store_true", help="抓 1920 标准（OneDragon 坐标）")
    ap.add_argument("--full", action="store_true", help="抓整个虚拟桌面")
    ap.add_argument("--name", default="", help="存盘文件名（默认 live_4k/std/full）")
    args = ap.parse_args()
    if args.full:
        img = grab_full()
        save(img, args.name or "live_full.png")
    elif args.std:
        img = grab_1080()
        save(img, args.name or "live_std.png")
    else:
        img = grab_4k()
        save(img, args.name or "live_4k.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
