# -*- coding: utf-8 -*-
"""闸门 ㊲：**bool 函数的循环体里不许裸 `return`**（2026-12-15 失效分析）。

事故：`runner._our_loop` 的「①.7 事件页」分支里是一个裸 `return` ——
它来自 2026-11-28 `d3856717`「修 continue-not-in-loop 语法错误（3 处改为 return）」：
那次把 3 个 `continue` 一起换成 `return`，其中 2 处所在函数确实不是循环（对的），
第 3 处就在 `_our_loop` 的 `while` 里（`continue` 本来就合法）⇒ 埋下 bug。
后果：_our_loop 返回 None ⇒ 连续跑 11 分钟后静默结束（`[连续] 结束 ok=None`）。

规则（纯 AST，零误报口径）：
  对 **返回类型标注为 bool / Optional[bool]** 的函数：其 `while` / `for` 循环体内
  出现 **裸 return**（`return` 不带值）⇒ FAIL（裸 return 返回 None，bool 契约破了）。
  带值的 return（`return bool(self.result)` / `return True` / `return False`）放行。
  不带 bool 标注的函数不管（那边裸 return 多半是早退，合法）。

实测基线（2026-12-15）：全仓 `src/` 里符合该口径的只有 1 处 —— 就是本 bug 本身；
修掉后为 0，所以闸门从 0 起步，不留白名单。

用法：
    python tools/dbg/loop_bare_return_gate.py
    python tools/dbg/loop_bare_return_gate.py --selftest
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
SRC = os.path.join(REPO, "src")
BOOL_ANNS = ("bool", "bool | None", "Optional[bool]")


def _ann(fn: ast.FunctionDef) -> str:
    try:
        return ast.unparse(fn.returns) if fn.returns is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def scan_tree(tree: ast.AST) -> list[tuple[str, int, str]]:
    """返回 [(函数名, 行号, 说明)] —— bool 函数循环体内的裸 return。"""
    out: list[tuple[str, int, str]] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if _ann(fn) not in BOOL_ANNS:
            continue
        for loop in ast.walk(fn):
            if not isinstance(loop, (ast.While, ast.For)):
                continue
            for sub in ast.walk(loop):
                if isinstance(sub, ast.Return) and sub.value is None:
                    out.append((fn.name, sub.lineno,
                                "bool 函数的循环体里有裸 return（会返回 None）"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        good = ast.parse("def f() -> bool:\n    while True:\n        return True\n")
        bad = ast.parse("def f() -> bool:\n    while True:\n        return\n")
        g = scan_tree(good)
        b = scan_tree(bad)
        print("自测：good=%r bad=%r" % (g, b))
        return 0 if (not g and len(b) == 1) else 1

    bad = []
    n_files = 0
    for root, _dirs, files in os.walk(SRC):
        if "__pycache__" in root or ".install" in root:
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            p = os.path.join(root, f)
            n_files += 1
            try:
                tree = ast.parse(open(p, encoding="utf-8", errors="replace").read())
            except Exception:  # noqa: BLE001
                continue
            for fn, line, msg in scan_tree(tree):
                bad.append((os.path.relpath(p, REPO), line, fn, msg))

    print("扫描 %d 个 .py" % n_files)
    if bad:
        print("❌ 闸门 ㊲：%d 处 bool 函数的循环体里有裸 return：" % len(bad))
        for p, line, fn, msg in bad:
            print("   · %s:%d  %s()  %s" % (p, line, fn, msg))
        print("   修法：循环里要早退用 `continue`；要返回就写 `return False/True`（别裸 return）")
        return 1
    print("✅ 闸门 ㊲：bool 函数的循环体里没有裸 return")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
