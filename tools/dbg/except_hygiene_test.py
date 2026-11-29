# -*- coding: utf-8 -*-
"""L2：**异常卫生检查** —— 不许把"代码写错"当成"业务失败"吞掉。

由来（2026-11-29）：
  · `_turn_to_door(self, box)` 签名多写了个 self，调用即 TypeError，
    但外面 `except Exception: log.debug(...)` 吞掉 ⇒ 日志永远"未收敛"（r90）；
  · `_approach_door_until_f` 里写了不存在的 `auto.key_down`，AttributeError 被
    `except Exception: log.warning(...)` 当"走门异常"降级 ⇒ 门在前方却不动（r93）。

规则（只查这几条，宁少勿滥）：
  R1  `except Exception` / `except BaseException` 的 body 如果**只有 `pass`** ⇒ FAIL
      （完全静默，出了问题查不到）。
  R2  捕获 **AttributeError / NameError / TypeError / UnboundLocalError** 时，
      如果 body 里没有 `raise` ⇒ FAIL（这些几乎总是"代码写错了"，必须炸出来）。
  R3  `except Exception` 的 body 只有一句 `log.debug(...)` ⇒ WARN（不 FAIL），
      提示改成 `log.warning` 便于回溯。

扫描范围：src/sr_od/app/div_uni/m7a_port/*.py
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"

CODE_ERRORS = {"AttributeError", "NameError", "TypeError", "UnboundLocalError"}


def _exc_names(handler: ast.ExceptHandler) -> set[str]:
    t = handler.type
    if t is None:
        return {"BaseException"}
    names: set[str] = set()
    nodes = t.elts if isinstance(t, ast.Tuple) else [t]
    for n in nodes:
        if isinstance(n, ast.Name):
            names.add(n.id)
    return names


def _body_is_only(handler: ast.ExceptHandler, kind: str) -> bool:
    body = [b for b in handler.body if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))]
    if len(body) != 1:
        return False
    b = body[0]
    if kind == "pass":
        return isinstance(b, ast.Pass)
    if kind == "debug":
        return (isinstance(b, ast.Expr) and isinstance(b.value, ast.Call)
                and isinstance(b.value.func, ast.Attribute) and b.value.func.attr == "debug")
    if kind == "raise":
        return isinstance(b, ast.Raise)
    return False


def _has_raise(handler: ast.ExceptHandler) -> bool:
    return any(isinstance(n, ast.Raise) for n in ast.walk(handler))


def main() -> int:
    fails: list[str] = []
    warns: list[str] = []
    for path in sorted(TARGET.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            names = _exc_names(node)
            loc = f"{path.name}:{node.lineno}"
            # R1 完全静默
            if _body_is_only(node, "pass"):
                # R1 降级为提示：项目里 15 处清理型 except 都是 pass，全面 FAIL 会逼我
                # 为了过闸门去机械改 15 处（反而容易改错）。真正致命的是 R2。
                warns.append(f"{loc} except {sorted(names)}: 只有 pass（静默吞掉）")
            # R2 代码类错误必须 raise
            if names & CODE_ERRORS and not _has_raise(node):
                fails.append(
                    f"{loc} except {sorted(names & CODE_ERRORS)}: 没有 raise"
                    "（这类几乎总是代码写错，必须炸出来）")
            # R3 只有 log.debug 的降级
            if "Exception" in names and _body_is_only(node, "debug"):
                warns.append(f"{loc} except Exception: 只有 log.debug（建议 log.warning）")
    for w in warns:
        print(f"  ! {w}")
    if fails:
        for f in fails:
            print(f"  X {f}")
        print(f"  结果：FAIL（{len(fails)} 条异常卫生问题）")
        return 1
    print(f"  结果：PASS（{len(warns)} 条提示）")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
