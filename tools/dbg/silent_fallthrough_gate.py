# -*- coding: utf-8 -*-
# 排查实验（非单步）：本文件只做 AST 静态检查，不驱动游戏
"""闸门 ㉙：**决策分支不许静默降级**（作者 2026-12-14 要求）。

本文件只做 AST 静态检查，不跑单步、不操作游戏（单步入闸门另见 tools/dbg/step.py）。

事故（2026-12-13 22:44）：
    `_ENGAGE_TRIED_AREAS |= _load_engage_tried()` 让 `_battle_step()` 抛 UnboundLocalError，
    调用处是这样写的：

        except Exception as _e_bt:                      # noqa: BLE001
            log.warning("战斗分支异常：%s: %s", ...)     # ← 只记日志，然后往下走

    ⇒ 战斗分支整段失效，流程继续落到"盲走"，真机表现「首领区不开怪、只会盲走 5 步」，
      而 **30 道闸全绿**（异常卫生闸只查"空 except"，记了日志就算合规）。

规则（AST，零噪音版）：
    在**决策函数**里，如果一个 `try` 包住了对**子决策函数**的调用
    （`_battle_step` / `_handle_*` / `_flow_step*` / `_search_two_*` / `_reset_position_*`），
    那么它的宽 `except` 处理器**必须**以 `raise` / `return` / `continue` 结束 ——
    不许记个日志就继续往下跑。

    只查这一种组合：实测全仓正好 1 处（就是今天那处），所以不需要存量基线；
    真需要放过时用 `--baseline <file>` 登记行号。

用法：
    python tools/dbg/silent_fallthrough_gate.py
    python tools/dbg/silent_fallthrough_gate.py --selftest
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
RUNNER = os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "runner.py")

#: 被看作"决策函数"的命名前缀
DECISION_PREFIX = ("_flow_step", "_battle_step", "_handle_", "_engage",
                   "_search_two", "_reset_position")
#: 被看作"子决策调用"的命名前缀（这些调用失败必须显式暴露）
CALLEE_PREFIX = ("_battle_step", "_handle_", "_flow_step", "_search_two", "_reset_position")


def _is_broad(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:                       # bare except
        return True
    return isinstance(t, ast.Name) and t.id in ("Exception", "BaseException")


def _terminal(handler: ast.ExceptHandler) -> bool:
    for st in handler.body:
        if isinstance(st, (ast.Raise, ast.Return, ast.Continue, ast.Break)):
            return True
    return False


def _called_names(nodes) -> list:
    out = []
    for n in nodes:
        for c in ast.walk(n):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name):
                out.append(c.func.id)
    return out


def scan(path: str) -> list:
    """返回违规列表 ``[(函数名, except 行号, 子调用名)]``。"""
    with open(path, encoding="utf-8", errors="replace") as fh:
        tree = ast.parse(fh.read())
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith(DECISION_PREFIX):
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Try):
                continue
            calls = [c for c in _called_names(sub.body)
                     if c.startswith(CALLEE_PREFIX) and c != node.name]
            if not calls:
                continue
            for h in sub.handlers:
                if _is_broad(h) and not _terminal(h):
                    bad.append((node.name, h.lineno, calls[0]))
    return sorted(bad, key=lambda t: t[1])


def _selftest() -> int:
    """用一段**故意违规**的源码验证规则真的会红。"""
    bad_src = (
        "def _flow_step_x():\n"
        "    try:\n"
        "        return _battle_step()\n"
        "    except Exception as e:\n"
        "        log.warning('boom %s', e)\n"
        "    return 'fallthrough'\n"
    )
    ok_src = bad_src.replace(
        "        log.warning('boom %s', e)\n",
        "        return 'BLOCKED_X: %s' % e\n")
    import tempfile

    def run(src):
        fd, path = tempfile.mkstemp(suffix=".py")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(src)
        try:
            return scan(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    b, o = run(bad_src), run(ok_src)
    print("自测：违规写法命中 =", b)
    print("自测：合规写法命中 =", o)
    return 0 if (len(b) == 1 and not o) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="闸门 ㉙ 决策分支不许静默降级")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--baseline", default="", help="登记行号的文件（每行一个 'fn:lineno'）")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()

    if not os.path.isfile(RUNNER):
        print("❌ 闸门 ㉙：找不到 %s" % RUNNER)
        return 1
    bad = scan(RUNNER)
    allowed = set()
    if args.baseline and os.path.isfile(args.baseline):
        with open(args.baseline, encoding="utf-8") as fh:
            allowed = {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
    real = [t for t in bad if "%s:%d" % (t[0], t[1]) not in allowed]
    if real:
        print("❌ 闸门 ㉙：决策函数里的宽 except 静默降级（必须 raise/return/continue）：")
        for name, ln, callee in real:
            print("   %s:%d  包住了 %s() ⇒ 只记日志就往下走" % (name, ln, callee))
        print("   修法：改成 `return \"BLOCKED_<具名原因>\"` 或 raise；"
              "确需放过写进 --baseline。")
        return 1
    print("✅ 闸门 ㉙：决策分支没有静默降级（子树调用失败都会显式暴露）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
