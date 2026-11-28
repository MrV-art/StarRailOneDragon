# ASU 的 Screen 替身：统一返回 1920x1080 的 BGR ndarray。
#
# 原版用 BitBlt + GetDeviceCaps 算真实分辨率；我们由 OneDragon 归一化到 1920x1080，
# 所以 grab() 直接返回整帧（x/y 只是 ASU 里的窗口偏移，我们不吃这套偏移）。

from __future__ import annotations

from . import _io


class Screen:
    def __init__(self, w=1920, h=1080):
        self.w = w
        self.h = h
        self._rect = None

    def grab(self, x=0, y=0):
        return _io.capture_bgr()


__all__ = ["Screen"]
