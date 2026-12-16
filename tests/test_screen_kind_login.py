# -*- coding: utf-8 -*-
"""`_screen_kind()` 的 login 判据：实机 22:47 被「星穹列车-派对车厢」子串打穿（任务/货币战争页）。

修：`_train_hit` 改成 **精确等于「星穹列车」且在下半屏** (y>=0.75)；真登录页仍判 login
（fixture `tests/fixtures/ui/login__开始游戏.png`：右侧图标 4 + 版本号 True 已够 2 分，且「星穹列车」在 (0.499,0.842)）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_train_substring_does_not_mean_login(monkeypatch):
    """任务/货币战争页（有「星穹列车-派对车厢」、没有右侧图标/版本号）不许判 login。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    rows = [
        ("任务", 0.06, 0.04),
        ("全部任务", 0.17, 0.04),
        ("星穹列车-派对车厢", 0.12, 0.47),
        ("二相乐园-鸽川区", 0.12, 0.50),
    ]
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda bgr=None: list(rows))
    monkeypatch.setattr(R, "_screen_kind_roi", lambda bgr=None: (None, None))
    monkeypatch.setattr(R, "_f_prompt", lambda: False)
    monkeypatch.setattr(R, "_main_screen_score", lambda frame: 0.0)
    got = R._screen_kind(bgr=None)
    assert got != "login", "「星穹列车-派对车厢」子串不该判 login（实机 22:47 事故）"


def test_real_login_fixture_still_login():
    """真登录页 fixture 仍必须是 login（收紧不能把它弄丢）。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    p = ROOT / "tests" / "fixtures" / "ui" / "login__开始游戏.png"
    img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None
    if img.shape[0] != 1080:
        img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
    assert R._screen_kind(bgr=img) == "login"
