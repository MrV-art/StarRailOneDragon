# -*- coding: utf-8 -*-
"""闸门 ㉛：**新模块的 mypy 零错误**（作者 2026-12-14 要求，棘轮）。

背景：`mypy` 首轮扫 `runner.py` 报 **152 条**（`union-attr`「None 被当对象用」为主，
正是 `_door_width` 宽=0 那一类）。一次性清零不现实，所以只对**新增模块**零容忍，
存量文件不查 —— 与 ㉖（裸 OCR 棘轮）、㉚（覆盖率棘轮）同一套思路。

清单 `tools/dev/mypy_strict_files.txt`：每行一个相对路径（`#` 开头为注释）。
往清单里加文件很容易（改一行）；从清单里删文件需要理由（等于降低标准）。

用法：
    python tools/dbg/mypy_strict_gate.py
    python tools/dbg/mypy_strict_gate.py --list      # 打印当前清单与结果
    python tools/dbg/mypy_strict_gate.py --selftest  # 自测：故意造错必须红
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIST_FILE = os.path.join(REPO, "tools", "dev", "mypy_strict_files.txt")


def _py() -> str:
    """挑装了 mypy 的解释器（pre-commit 用的 S: python 里没有，仓库 venv 里有）。"""
    venv_py = os.path.join(REPO, ".venv", "Scripts", "python.exe")
    return venv_py if os.path.isfile(venv_py) else sys.executable


def _files() -> list:
    if not os.path.isfile(LIST_FILE):
        return []
    out = []
    with open(LIST_FILE, encoding="utf-8") as fh:
        for ln in fh:
            s = ln.strip()
            if s and not s.startswith("#"):
                out.append(s)
    return out


def _run_mypy(paths) -> tuple[int, str]:
    cmd = [_py(), "-m", "mypy", "--ignore-missing-imports", "--no-error-summary",
           "--follow-imports=skip", "--show-error-codes"] + list(paths)
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _selftest() -> int:
    """造一个必然报错的临时文件，验证闸门真的会红。"""
    fd, path = tempfile.mkstemp(suffix=".py")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("def f(x: int) -> str:\n    return x\n")
    try:
        code, out = _run_mypy([path])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    print("自测：mypy 返回码 =", code)
    print("自测：输出首行 =", (out.strip().splitlines() or [""])[0])
    return 0 if code != 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="闸门 ㉛ 新模块 mypy 零错误")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()

    files = _files()
    if not files:
        print("⚠️ 闸门 ㉛：清单为空（%s）⇒ 跳过" % LIST_FILE)
        return 0
    missing = [f for f in files if not os.path.isfile(os.path.join(REPO, f))]
    if missing:
        print("❌ 闸门 ㉛：清单里的文件不存在（删文件请同时改清单）：")
        for f in missing:
            print("   " + f)
        return 1
    code, out = _run_mypy(files)
    if args.list:
        print("清单 %d 个文件：%s" % (len(files), ", ".join(os.path.basename(f) for f in files)))
        print(out.strip() or "（无输出）")
    if code != 0:
        print("❌ 闸门 ㉛：以下新模块 mypy 报错（存量文件不在范围内）：")
        for ln in out.strip().splitlines()[:20]:
            print("   " + ln)
        return 1
    print("✅ 闸门 ㉛：%d 个新模块 mypy 零错误（%s）"
          % (len(files), ", ".join(os.path.basename(f) for f in files)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
