# -*- coding: utf-8 -*-
"""闸门 ㊱ 回归：**不许硬编码截图 bbox**（2026-12-15 4K→1080p 事故）。

事故：4K 屏（3840×2160）写 `ImageGrab.grab(bbox=(0,0,1920,1080))` ⇒ 只抓到左上 1/4，
于是误判"面板被放大/没有提示字"。闸门要把这种写法挡在提交前。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools" / "dbg") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools" / "dbg"))

import grab_size_gate as G


def test_flags_literal_bbox():
    src = "from PIL import ImageGrab\nImageGrab.grab(bbox=(0, 0, 1920, 1080))\n"
    assert G.scan_text(src), "硬编码 bbox 必须被抓出来"
    assert G.scan_text("x = grab(bbox=(0,0,3840,2160))\n")


def test_allows_variable_bbox_and_all_screens():
    assert G.scan_text("from PIL import ImageGrab\nImageGrab.grab(bbox=(l,t,l+w,t+h))\n") == []
    assert G.scan_text("from PIL import ImageGrab\nImageGrab.grab(all_screens=True)\n") == []


def test_repo_has_no_hardcoded_bbox():
    """仓库现状必须干净（否则这个用例会红）。"""
    bad = []
    for d in ("src", "tools", "tests"):
        for p in (ROOT / d).rglob("*.py"):
            if any(x in p.parts for x in (".venv", ".install", "build", "dist", "__pycache__")):
                continue
            try:
                bad += G.scan_text(p.read_text(encoding="utf-8", errors="replace"), str(p))
            except OSError:
                pass
    assert bad == [], "仓库里有硬编码 bbox：%s" % bad
