# -*- coding: utf-8 -*-
"""闸门 ㊱：**不许硬编码截图 bbox**（2026-12-15 4K→1080p 事故）。

事故：4K 屏（3840×2160）上写了 `ImageGrab.grab(bbox=(0,0,1920,1080))`，
实际只抓到**左上 1/4** ⇒ 把整屏误当成"面板被放大/没有提示字"。

规则（静态、毫秒级）：
  扫描 src/ tools/ tests/ 里所有 `xxx.grab(bbox=...)` 调用：
    · bbox 是**数字字面量**（元组里的常量数字）⇒ FAIL
    · 只允许「变量传参」（如 `bbox=(left, top, left+width, top+height)`）
      或「不传 bbox / all_screens=True」
  出错时提示改用 `tools/dbg/shot.py` 的 grab_4k()/grab_1080()/grab_full()。

用法：
    python tools/dbg/grab_size_gate.py
    python tools/dbg/grab_size_gate.py --selftest
"""
from __future__ import annotations

import argparse
import ast
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCAN_DIRS = ("src", "tools", "tests")
SKIP_DIRS = {".venv", ".install", "build", "dist", "__pycache__", ".git"}


def _literal_numbers(node) -> bool:
    """bbox 表达式里是不是全是常量数字（即硬编码）。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return True
    if isinstance(node, (ast.Tuple, ast.List)):
        return any(_literal_numbers(e) for e in node.elts)
    return False


def scan_text(src: str, path: str = "<mem>") -> list[str]:
    """返回问题列表（供测试直接调）。"""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = getattr(fn, "attr", None) or getattr(fn, "id", None)
        if name != "grab":
            continue
        for kw in node.keywords:
            if kw.arg == "bbox" and _literal_numbers(kw.value):
                bad.append("%s:%d  ImageGrab.grab(bbox=数字字面量) ⇒ 可能是硬编码裁剪"
                           % (path, node.lineno))
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        bad_cases = [
            "from PIL import ImageGrab\nImageGrab.grab(bbox=(0, 0, 1920, 1080))\n",
            "x = grab(bbox=(0,0,3840,2160))\n",
        ]
        ok_cases = [
            "from PIL import ImageGrab\nImageGrab.grab(all_screens=True)\n",
            "from PIL import ImageGrab\nImageGrab.grab(bbox=(left, top, left+w, top+h))\n",
        ]
        for c in bad_cases:
            if not scan_text(c):
                print("自测失败：没抓出", c)
                return 1
        for c in ok_cases:
            if scan_text(c):
                print("自测失败：误报", c)
                return 1
        print("自测通过")
        return 0

    bad: list[str] = []
    n_files = 0
    for d in SCAN_DIRS:
        root_dir = os.path.join(REPO, d)
        for root, dirs, files in os.walk(root_dir):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for f in files:
                if not f.endswith(".py"):
                    continue
                p = os.path.join(root, f)
                n_files += 1
                try:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        src = fh.read()
                except OSError:
                    continue
                rel = os.path.relpath(p, REPO).replace("\\", "/")
                bad += scan_text(src, rel)

    print("扫描 %d 个 .py" % n_files)
    if bad:
        print("❌ 闸门 ㊱：发现硬编码截图 bbox（4K 屏会被静默裁成 1/4）：")
        for b in bad:
            print("   · " + b)
        print("   修法：用 tools/dbg/shot.py 的 grab_4k() / grab_1080() / grab_full()；")
        print("         若必须用 ImageGrab，传变量或用 all_screens=True（不传 bbox）。")
        return 1
    print("✅ 闸门 ㊱：没有硬编码的截图 bbox")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
