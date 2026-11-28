# ASU keyops 的 SendInput 版。
#
# 原版用 pyautogui.keyDown/Up；本机崩铁只认 SendInput，所以走 _io。

from __future__ import annotations

import threading
import time

from . import _io
from .config import config


def get_mapping(x):
    if x in config.origin_key:
        x = config.mapping[config.origin_key.index(x)]
    return x


def keyDown(x):
    _io.key_down(get_mapping(x))


def keyUp(x):
    if config.long_press_sprint and x == "w":
        _io.key_up(get_mapping("shift"))
    _io.key_up(get_mapping(x))


class KeyController:
    # ASU 原版的按键调度线程（供 diver 的 run_static 用）
    def __init__(self, father):
        self.events = []
        self.fff = 0
        self.father = father
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while not getattr(self.father, "_stop", True):
            if self.fff:
                keyDown("f")
                time.sleep(0.02)
                keyUp("f")
            else:
                time.sleep(0.1)
            for event in list(self.events):
                if event["type"] == "down":
                    keyDown(event["key"])
                elif event["type"] == "up":
                    keyUp(event["key"])
