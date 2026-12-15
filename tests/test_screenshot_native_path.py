# -*- coding: utf-8 -*-
"""`Screenshot.take_screenshot` 原生 4K 路径回归（2026-12-15 作者报的 4K→1080 问题）。

事故：4K 屏（3840×2160）上 `auto.screenshot` 拿到的是 **4K 左上 1/4**（1920×1080 裁图），
不是缩放到 1080 的整帧。原因在 `take_screenshot`：

    native = capture_native(title)           # 4K 帧
    img0 = cv2.resize(img0, (1920,1080))     # 缩好了……
    left, top, width, height = 0, 0, 1920, 1080
    ...
    image = capture_screen_with_mss(region)  # ← 又把 img0 丢掉了，mss 抓 (0,0,1920,1080)
                                             #   = 4K 屏左上 1/4

实测（修复前）：auto.screenshot 与 4K 左上 1/4 平均差 **0.25**、与真正下采样平均差 **82**；
修复后：与下采样 **0.23**、与 1/4 差 **81.69**。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_native_path_uses_the_resized_frame(monkeypatch):
    """有原生帧时：**直接用缩放后的 img0 裁剪**，不许再 mss 抓 4K 左上 1/4。"""
    from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot

    fake = np.zeros((2160, 3840, 3), np.uint8)
    fake[:, :, 2] = 255          # BGR 全红
    fake[:, :, 0] = 0
    fake[:, :, 1] = 0

    monkeypatch.setattr(Screenshot, "_frame_provider", None)
    monkeypatch.setattr(Screenshot, "get_window", staticmethod(lambda title: object()))
    monkeypatch.setattr(Screenshot, "capture_native", staticmethod(lambda title: (fake, (3840, 2160))))

    def _boom(region):
        raise AssertionError("有原生帧时不该走 mss（那就是 4K 左上 1/4 的来源）")

    monkeypatch.setattr(Screenshot, "capture_screen_with_mss", staticmethod(_boom))

    res = Screenshot.take_screenshot("x")
    assert res, "take_screenshot 应该成功"
    img, pos, scale = res
    assert img.size == (1920, 1080), "必须是 1920×1080"
    assert pos == (0, 0, 1920, 1080)
    arr = np.asarray(img)
    assert arr[0, 0, 0] > 200, "应当是整帧红（RGB），不是左上 1/4 裁图"


def test_native_path_respects_crop(monkeypatch):
    """crop 仍按比例生效（0,0,1,1 之外的裁剪不变）。"""
    from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot

    fake = np.zeros((2160, 3840, 3), np.uint8)
    monkeypatch.setattr(Screenshot, "_frame_provider", None)
    monkeypatch.setattr(Screenshot, "get_window", staticmethod(lambda title: object()))
    monkeypatch.setattr(Screenshot, "capture_native", staticmethod(lambda title: (fake, (3840, 2160))))
    monkeypatch.setattr(Screenshot, "capture_screen_with_mss",
                        staticmethod(lambda region: (_ for _ in ()).throw(AssertionError("不该走 mss"))))

    res = Screenshot.take_screenshot("x", crop=(0.5, 0.5, 0.25, 0.25))
    img, pos, scale = res
    assert img.size == (480, 270), img.size
    assert pos == (960, 540, 480, 270), pos
