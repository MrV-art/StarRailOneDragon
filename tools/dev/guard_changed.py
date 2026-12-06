#!/usr/bin/env python
"""改动文件的静态闸（项目自带，跨平台，不依赖 pre-commit 框架）。

为什么单独一个：
    `.pre-commit-config.yaml` 里的 23 道闸用的是 **Windows 绝对路径**
    （`S:/_PROGRAM_Python/python.exe`、`.venv/Scripts/python.exe`），
    在 GitHub Actions / Linux 上跑不了；而且 `tools/dbg/precommit.py` 的静态目标
    写死成 `m7a_port/runner.py` 一个文件，改了 `tools/**` 根本拦不住。

本脚本只查 **本次改动/新增的 .py**，所以不会被 `asud/utils.py` 那批历史 F841
（`docs/静态检查范围.md` §2 的豁免区）拖红。

用法::

    python tools/dev/guard_changed.py            # 工作区改动（git status）
    python tools/dev/guard_changed.py --staged   # 暂存区（给 pre-commit 钩子用）
    python tools/dev/guard_changed.py --all      # 全仓库（CI 用）
    python tools/dev/guard_changed.py --list     # 只列出将被检查的文件

退出码：0 = 通过；1 = 有错（会打印是哪条规则、哪个文件、哪一行）。
"""

from __future__ import annotations

import argparse
import py_compile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOCK_RULES = "F821,F811,F841"
PY_SUFFIX = ".py"

# 这些目录不查（构建产物 / 第三方 / 运行时数据）
SKIP_PARTS = {".venv", "venv", ".git", "node_modules", "__pycache__", "build", "dist", ".runtime"}


def _reconfigure() -> None:
    # 本机控制台是 GBK：中文/✓ 一律 replace，别让脚本自己崩
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{out.stderr.strip()}")
    return out.stdout


def _pick_python() -> str:
    """优先项目自带 venv（3.11 + 依赖齐全），否则用当前解释器。"""
    for cand in (
        ROOT / ".venv" / "Scripts" / "python.exe",
        ROOT / ".venv" / "bin" / "python",
    ):
        if cand.is_file():
            return str(cand)
    return sys.executable


def collect(mode: str) -> list[Path]:
    paths: set[Path] = set()
    if mode == "all":
        paths = {p for p in ROOT.rglob("*" + PY_SUFFIX) if p.is_file()}
    elif mode == "staged":
        for line in _git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines():
            if line.strip().endswith(PY_SUFFIX):
                paths.add(ROOT / line.strip())
    elif mode.startswith("diff:"):
        ref = mode.split(":", 1)[1]
        for line in _git("diff", "--name-only", "--diff-filter=ACMR", f"{ref}...HEAD").splitlines():
            if line.strip().endswith(PY_SUFFIX):
                paths.add(ROOT / line.strip())
    else:
        # -uall：未跟踪目录展开成文件（否则新目录只显示一层，里面的 .py 全漏）
        for line in _git("status", "--porcelain", "-uall").splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip().strip('"')
            if path.endswith(PY_SUFFIX):
                paths.add(ROOT / path)
    keep = []
    for p in sorted(paths):
        try:
            rel = p.resolve().relative_to(ROOT)
        except ValueError:
            continue
        if any(part in SKIP_PARTS for part in rel.parts):
            continue
        if p.is_file():
            keep.append(p)
    return keep


def check_syntax(files: list[Path]) -> list[str]:
    bad: list[str] = []
    for f in files:
        try:
            py_compile.compile(str(f), doraise=True)
        except py_compile.PyCompileError as exc:
            bad.append(f"[语法] {f.relative_to(ROOT)}: {exc.msg.splitlines()[-1] if exc.msg else exc}")
    return bad


def _pick_ruff() -> list[str]:
    """找 ruff：项目 venv 里的 exe 优先（本机就是这么装的），否则退 `python -m ruff`。"""
    for cand in (
        ROOT / ".venv" / "Scripts" / "ruff.exe",
        ROOT / ".venv" / "bin" / "ruff",
    ):
        if cand.is_file():
            return [str(cand)]
    return [_pick_python(), "-m", "ruff"]


def check_ruff(files: list[Path]) -> list[str]:
    if not files:
        return []
    cmd = [*_pick_ruff(), "check", *[str(f) for f in files],
           "--select", BLOCK_RULES, "--output-format", "concise", "--no-cache"]
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if out.returncode == 0:
        return []
    text = (out.stdout or "") + (out.stderr or "")
    if "No module named ruff" in text or "could not be found" in text.lower() or "不是内部或外部命令" in text:
        print("[warn] 没找到 ruff（项目 venv 或 PATH）→ 只跑了语法检查", flush=True)
        return []
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith(("warning:", "Found "))]
    return [f"[{BLOCK_RULES}] {ln}" for ln in lines]


def require_clean(mode: str = "worktree") -> None:
    """**入口自检**用：不通过就打印原因并 `SystemExit(1)`。

    给 `tools/run_daily.py` / `tools/dbg/step_session.py` 这类入口调用，
    目的：改完代码**直接跑**（不提交）也走同一道静态闸，不靠自觉。
    """
    _reconfigure()
    files = collect(mode)
    if not files:
        print("[入口自检] 没有改动的 .py 文件 → 放行", flush=True)
        return
    problems = check_syntax(files) + check_ruff(files)
    if problems:
        print(f"\n❌ [入口自检] {len(files)} 个改动文件未通过：", flush=True)
        for p in problems:
            print("   " + p, flush=True)
        print("\n修好再跑；救急可加 --no-guard（提交与 CI 仍会拦）。", flush=True)
        raise SystemExit(1)
    print(f"[入口自检] {len(files)} 个改动文件 ✅", flush=True)


def main() -> int:
    _reconfigure()
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true", help="只查暂存区（给 pre-commit 钩子）")
    ap.add_argument("--all", action="store_true", help="全仓库（CI）")
    ap.add_argument("--diff", default=None, metavar="REF",
                    help="只查相对某个 ref 改动的文件，如 --diff origin/main（CI/PR 用）")
    ap.add_argument("--list", action="store_true", help="只列出将检查的文件")
    args = ap.parse_args()

    if args.diff:
        mode = f"diff:{args.diff}"
    else:
        mode = "staged" if args.staged else ("all" if args.all else "worktree")
    files = collect(mode)
    if args.list:
        for f in files:
            print(f.relative_to(ROOT))
        print(f"共 {len(files)} 个文件")
        return 0
    if not files:
        print("没有改动的 .py 文件 → 闸门放行")
        return 0

    print(f"检查 {len(files)} 个改动文件（{mode}）：语法 + ruff {BLOCK_RULES}")
    problems = check_syntax(files) + check_ruff(files)
    if problems:
        print("\n❌ 静态闸未通过：")
        for p in problems:
            print("   " + p)
        print("\n修好再提交/运行；救急可 `git commit --no-verify`（CI 仍会拦）。")
        return 1
    print("✅ 静态闸通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
