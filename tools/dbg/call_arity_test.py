# -*- coding: utf-8 -*-
"""**调用参数审计**：抓"签名与调用不匹配"这一类静默错误。

由来（2026-11-29 r90 实测）：
    `_turn_to_door(self, box, ...)` 是模块级函数却留着 self，
    调用方 `_turn_to_door(box)` 把 box 当成 self -> TypeError -> 被 `except Exception` 吞掉
    -> 门明明在画面正中，日志却永远写"未收敛" -> 一遍遍重置。
    这类错误 **ruff/pytest 都抓不到**（代码能编译、能跑，只是永远走异常分支）。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path


def _params(node: ast.FunctionDef) -> tuple[list[str], int, bool]:
    a = node.args
    # 模块级函数**不剥 self**：本文件里有些函数虽然形参叫 self，但还是**模块级**的，
    # 调用方写的是 `_func(self)`（显式把实例传进去）。剥掉 self 反而会误报。
    # 真正要抓的是「定义收了 N 个，调用只给 N-1 个」这种情况（如 _turn_to_door(box)）。
    names = [x.arg for x in a.posonlyargs + a.args]
    required = len(names) - len(a.defaults)
    return names, required, a.vararg is not None


def audit(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    sigs: dict[str, tuple[list[str], int, bool]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            sigs[node.name] = _params(node)

    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name = node.func.id
        if name not in sigs:
            continue
        names, required, variadic = sigs[name]
        if variadic:
            continue
        if any(isinstance(x, ast.Starred) for x in node.args):
            continue
        n_pos = len(node.args)
        kw_names = {k.arg for k in node.keywords if k.arg}
        if n_pos > len(names):
            problems.append(
                f"{path.name}:{node.lineno} 调用 {name}() 传了 {n_pos} 个位置参数，"
                f"但最多收 {len(names)} 个 -> 必抛 TypeError（且常被 except 吞掉）")
            continue
        missing = names[n_pos:required]
        uncovered = [m for m in missing if m not in kw_names]
        if uncovered:
            problems.append(
                f"{path.name}:{node.lineno} 调用 {name}() 缺少必填参数 {uncovered}"
                f"（已给 {n_pos} 个位置 + {sorted(kw_names)}）-> 必抛 TypeError")
        # ★ R3（2026-11-29 20:2x，r97 秒退）：同一参数**既按位置又按关键字**传入
        #   ⇒ TypeError: got multiple values。由来：`_turn_to_door(self, cand, max_steps=1)`，
        #   我把签名从 (self, box, max_steps) 改成 (box, max_steps) 后这行就炸了，
        #   外层 except Exception 吞掉 ⇒ 事件区一秒退出，日志只剩 LOOP_ERROR。
        for i, kw in enumerate(node.keywords):
            if kw.arg and kw.arg in names and names.index(kw.arg) < n_pos:
                problems.append(
                    f"{path.name}:{node.lineno} 调用 {name}()：参数 {kw.arg} "
                    f"既按位置又按关键字传入 -> 必抛 TypeError")
    return problems


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        "src/sr_od/app/div_uni/m7a_port/runner.py")
    problems = audit(target)
    if problems:
        print(f"  X 发现 {len(problems)} 处调用/签名不匹配：")
        for p in problems:
            print("   ", p)
        return 1
    print(f"  OK 调用参数审计通过（{target.name}：模块级函数调用与签名一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

def _conflict_check(tree: ast.AST, funcs: dict) -> list[str]:
    """R3：同一次调用里，某个参数**既按位置又按关键字**传入 ⇒ TypeError。

    由来（2026-11-29 20:2x，r97 秒退 LOOP_ERROR）：
      `_turn_to_door(self, cand, max_steps=1)` —— 我把签名 `(self, box, ...)` 改成 `(box, ...)` 后，
      这行变成 box=self、max_steps 既按位置(cand)又按关键字(1) ⇒ TypeError；
      外层 `except Exception` 吞掉后，事件区**一秒就退出**，日志只留下 LOOP_ERROR。
    """
    bad: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        fd = funcs.get(node.func.id)
        if fd is None:
            continue
        params = [a.arg for a in fd.args.args]
        npos = len(node.args)
        if npos == 0:
            continue
        for kw in node.keywords:
            if kw.arg and kw.arg in params and params.index(kw.arg) < npos:
                bad.append(f"第 {node.lineno} 行 {node.func.id}(...)：参数 {kw.arg} "
                           f"既按位置又按关键字传入 ⇒ TypeError")
    return bad
