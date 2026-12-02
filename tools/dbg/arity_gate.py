# -*- coding: utf-8 -*-
"""静态闸门 #25：**返回值解包数量必须与函数实际返回的元组长度一致**。

由来（2026-12-02 实机，浪费很久）：
    `runner._door_state_stable()` 返回 `(state, box, rule)` **三个值**，
    而 `tools/dbg/plan_step.py` 里写的是 `_d_state, _d_box = R._door_state_stable(...)`
    ⇒ 每次调用都抛 `ValueError: too many values to unpack (expected 2)`，
      被 `except` 吞掉 ⇒ 预演永远报「门态判定异常 ValueError」，门态退化成 None。
    离线拿 130 帧直接调该函数 **0 异常** ⇒ 函数本身没错，是**调用方没跟上签名**。

判据（纯 AST，毫秒级）：
    1. 扫全仓函数定义，收集"所有 return 都是同一元组长度的函数" ⇒ {函数名: 长度}
       （`return None` / 无 return / return 长度不一致的，一律不收集 —— 只对确定的函数设闸）
    2. 扫所有赋值语句 `a, b[, c] = xxx.func(...)`，若 func 在表里且解包数 ≠ 长度 ⇒ FAIL
    3. 同一文件内直接 `func(...)`（自调用）也按函数名匹配

豁免：`asud/`（M7A 原样搬运的第三方代码，风格不同，不参与）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
SKIP_DIRS = {"asud", "__pycache__", ".venv"}


def iter_py(base: Path):
    for p in base.rglob("*.py"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        yield p


def collect_return_arity(files: list[Path]) -> dict[str, int]:
    """函数名 → 元组长度。

    只收**全仓唯一同名**的函数：工具里同名函数太多（`run()` 之类），
    按名字全局匹配会大量误报（实测首跑 10 处全是假阳性）。
    """
    by_name: dict[str, dict[str, int]] = {}
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            lens = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return):
                    v = sub.value
                    if isinstance(v, ast.Tuple):
                        lens.add(len(v.elts))
                    else:
                        lens.add(1)
            if len(lens) == 1:
                n = lens.pop()
                if n >= 2:
                    by_name.setdefault(node.name, {})[str(f)] = n
    out: dict[str, int] = {}
    for name, per_file in by_name.items():
        if len(per_file) == 1:                     # 全仓唯一 ⇒ 可安全判定
            out[name] = next(iter(per_file.values()))
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    files = list(iter_py(SRC)) + list(iter_py(TOOLS))
    arity = collect_return_arity(files)
    print(f"  已收集 {len(arity)} 个「多返回值函数」作为闸门对象")

    bad: list[str] = []
    checked = 0
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not isinstance(node.value, ast.Call):
                continue
            fn = node.value.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if name not in arity:
                continue
            n_ret = arity[name]
            for tgt in node.targets:
                if not isinstance(tgt, ast.Tuple):
                    continue
                checked += 1
                if len(tgt.elts) != n_ret:
                    bad.append(
                        f"{f.relative_to(ROOT)}:{node.lineno}  `{name}()` 返回 {n_ret} 个值，"
                        f"这里只解包 {len(tgt.elts)} 个")

    print(f"  检查了 {checked} 处解包")
    if bad:
        print(f"  X {len(bad)} 处数量不一致：")
        for b in bad:
            print(f"    · {b}")
        print("  结果：FAIL —— 签名改了，调用方必须同步（这类错误会被 except 吞掉，很难发现）")
        return 1
    print("  结果：PASS（所有解包数量与函数返回一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
