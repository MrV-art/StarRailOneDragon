"""提交前检查：语法 + 静态规则 + 行为回归。任一失败 ⇒ 非 0 退出。

用法::

    python tools/dbg/precommit.py            # 全部检查
    python tools/dbg/precommit.py --fast     # 只查语法 + 静态规则（pre-commit 钩子用这个）

★ 2026-11-29 12:1x 作者要求（当天连吃三次同类事故后）：
   `_door_sig` / `_left_click_at` / `_click` / `TEXT_BLOCK_ROWS` 都是
   「**被调用但从未定义**」，而调用处包在 try/except 里 ⇒ NameError 被静默吞掉
   ⇒ 表现为「点了没反应 / 卡住 / 走位不动」。
   这类问题只有**静态检查**能提前抓到，所以设成提交必过闸门。
"""

import argparse
import subprocess
import sys

# 本机控制台是 GBK(936)：子进程输出里带 •/✓ 等字符会让本脚本 print 时崩掉（实测过），
# 所以先把自己两个流设成 utf-8 + errors=replace。
for _st in (sys.stdout, sys.stderr):
    try:
        _st.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

#: 命中就**拦提交**的规则（真 bug 类，不是风格问题）
BLOCK_RULES = "F821,F811,F841"

#: ruff 可执行文件候选（项目 venv 里没有 pip，实测系统 python 装了 ruff）
RUFF_CANDIDATES = (
    ROOT / ".venv" / "Scripts" / "ruff.exe",
    Path(r"S:\_PROGRAM_Python\Scripts\ruff.exe"),
    Path.home() / "AppData" / "Roaming" / "Python" / "Python39" / "Scripts" / "ruff.exe",
)

#: 没有 ruff.exe 时的回退：用系统 python 的模块方式（实测 S:\_PROGRAM_Python 装了 ruff）
RUFF_MODULE_PYTHONS = (
    Path(r"S:\_PROGRAM_Python\python.exe"),
)


def _run(cmd, timeout=900):
    print("  $ " + " ".join(str(c) for c in cmd))
    try:
        r = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        print("  X 执行失败: %s" % exc)
        return False
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if out:
        for line in out.splitlines()[-25:]:
            print("    " + line)
    return r.returncode == 0


def _ruff_cmd():
    for cand in RUFF_CANDIDATES:
        if cand.is_file():
            return [str(cand)]
    for py in RUFF_MODULE_PYTHONS:
        if py.is_file():
            return [str(py), "-m", "ruff"]
    return [sys.executable, "-m", "ruff"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true", help="只查语法与静态规则")
    args = ap.parse_args()
    py = sys.executable
    ok = True

    print("[1/4] 语法编译")
    ok &= _run([py, "-c",
                "import py_compile;py_compile.compile(r'%s', doraise=True)" % TARGET])

    print("[2/4] 静态检查（未定义名 / 重复定义 / 未使用变量）")
    ok &= _run(_ruff_cmd() + ["check", str(TARGET), "--select", BLOCK_RULES,
                              "--output-format", "concise", "--no-cache"])

    if args.fast:
        print("\n  --fast: 跳过回归")
        print("  " + ("OK 全部通过" if ok else "X 有检查未通过，不要提交"))
        return 0 if ok else 1

    print("[3/4] 回归：advance_loop_test")
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "latency_lint.py")])
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "stage_order_test.py")])
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "advance_loop_test.py")])
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "gate_selftest.py")])
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "hot_loop_test.py")])
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "enemy_detect_test.py")])
    print("[4/4] 回归：loop_smoke")
    ok &= _run([py, str(ROOT / "tools" / "dbg" / "loop_smoke.py")])

    print("\n  " + ("OK 全部通过" if ok else "X 有检查未通过，不要提交"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
