#!/usr/bin/env python
"""把仓库内置的 git 钩子接到本项目（每个 clone 跑一次即可）。

为什么要有这个：
    `.git/hooks/` **不进版本库** —— 换个 clone、换个人、换个 AI 会话就没有了。
    所以把钩子脚本放进 `tools/dev/`，用 `git config core.hooksPath` 指过去；
    这样"钩子"本身是项目的一部分，能随仓库分发。

用法::

    python tools/dev/setup_hooks.py          # 安装/更新
    python tools/dev/setup_hooks.py --check  # 只检查当前是否已接上
    python tools/dev/setup_hooks.py --remove # 撤销（恢复 git 默认 hooks 目录）

装完的效果：`git commit` 时自动跑
    1) pre-commit 框架（`.pre-commit-config.yaml` 里那 23 道闸，本机才有）
    2) `tools/dev/guard_changed.py --staged`（跨平台静态闸，改动文件）
任一不过 → 提交被拒。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GIT_DIR = ROOT / ".git"
HOOKS_DIR = "tools/dev/githooks"


def _reconfigure() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{out.stderr.strip()}")
    return out.stdout.strip()


def _hook_path() -> Path:
    return ROOT / HOOKS_DIR / "pre-commit"


def install() -> int:
    if not GIT_DIR.is_dir():
        print(f"❌ {ROOT} 不是 git 仓库")
        return 1
    if not _hook_path().is_file():
        print(f"❌ 找不到仓库内置钩子：{_hook_path()}")
        return 1
    # 让文件里的 shebang 在 Windows 上也能用：git 自带 sh 会解释它
    _git("config", "core.hooksPath", HOOKS_DIR)
    print(f"✅ core.hooksPath = {HOOKS_DIR}")
    print(f"✅ 提交时会跑：pre-commit 框架（若已装）+ {HOOKS_DIR}/pre-commit")
    print("\n提示：`.pre-commit-config.yaml` 的闸门要另外装框架才生效——")
    print("      python -m pip install pre-commit && python -m pre_commit install --install-hooks")
    return 0


def check() -> int:
    cur = ""
    try:
        cur = _git("config", "--get", "core.hooksPath")
    except SystemExit:
        cur = ""
    print(f"core.hooksPath = {cur or '(未设置 → 用 .git/hooks，仓库钩子不生效)'}")
    if cur == HOOKS_DIR:
        print("✅ 已接上仓库内置钩子")
        return 0
    print(f"❌ 未接上（应为 {HOOKS_DIR}）；跑一次 python tools/dev/setup_hooks.py")
    return 1


def remove() -> int:
    _git("config", "--unset", "core.hooksPath")
    print("✅ 已撤销 core.hooksPath（回到 .git/hooks）")
    return 0


def main() -> int:
    _reconfigure()
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查状态")
    ap.add_argument("--remove", action="store_true", help="撤销")
    args = ap.parse_args()
    if args.check:
        return check()
    if args.remove:
        return remove()
    return install()


if __name__ == "__main__":
    raise SystemExit(main())
