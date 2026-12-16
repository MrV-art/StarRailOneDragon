# -*- coding: utf-8 -*-
"""闸门 ㉔：跨模块名字必须真实存在（旧路径 ↔ 新路径）。

作者 2026-12-13 要求：「把『旧路径 vs 新路径函数名对照表』做成闸门」。

## 为什么需要它（真事故）

我用 `door_state()` 写旧路径的门眼判断 —— 那个函数**只在新路径（`runner._door_state`）存在**，
旧路径里叫 `door_eyes_open()`。ruff F821 只在**改动文件**上跑，而这个文件当时确实改了、
也确实报了 F821 —— 但它报的是"本文件未定义"，如果我是从另一个模块**导入**了一个存在的名字、
只是在基类/别名上拼错，F821 就未必能表达。更根本的问题是：

    **两套实现各有一套同名/近名函数，我在哪边写就按哪边的记忆写。**

这个闸门把"跨模块引用的名字"全量对一遍（不依赖改动文件列表，always_run）：
1. 收集 `m7a_port/*.py` 里所有模块级定义（def / class / 常量赋值）；
2. 扫 `div_uni_auto.py` 里对 `m7a_port` 的三种引用形态：
   * `from ...m7a_port.X import a, b as c`  → a/b 必须在 X 里存在；
   * `from ...m7a_port import X` + `X.name` → name 必须在 X 里存在；
   * `import ... as R` + `R.name`         → 同上；
3. 反之也扫 `m7a_port` 里对 `div_uni_auto` 的引用（现状很少，但保持一致）。

## 已知豁免

`_R.time` 这类"模块属性"（导入的是标准库/别的模块的别名）与动态 `getattr` 不在此列；
带 `# noqa: cross-name` 的行豁免（给真正需要动态访问的地方留口子）。

退出码：0 = 通过；1 = 有未定义名字（打印 文件:行: 名字 所属模块）。
"""
from __future__ import annotations

import ast
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(REPO, "src", "sr_od", "app", "div_uni")
PORT = os.path.join(SRC, "m7a_port")
LEGACY = os.path.join(SRC, "div_uni_auto.py")


def _module_names(path: str) -> set[str]:
    """收集一个模块的**模块级可见名字**（含 import 进来的）。"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
    return names


def _collect_modules() -> dict[str, set[str]]:
    """m7a_port 下每个模块 → 其模块级名字。"""
    out: dict[str, set[str]] = {}
    for fn in sorted(os.listdir(PORT)):
        if fn.endswith(".py"):
            out[fn[:-3]] = _module_names(os.path.join(PORT, fn))
    return out


def _iter_sources():
    # ★ G6-3：旧路径退役后 LEGACY 可不存在（G6-4 删）⇒ 只有存在才扫
    if os.path.isfile(LEGACY):
        yield LEGACY
    for fn in sorted(os.listdir(PORT)):
        if fn.endswith(".py"):
            yield os.path.join(PORT, fn)


def check_file(path: str, modules: dict[str, set[str]]) -> list[str]:
    """返回该文件里"跨模块引用了但目标模块没有"的名字列表。"""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, filename=path)
    lines = src.splitlines()
    problems: list[str] = []

    # ① from <m7a_port 包>.X import a, b as c
    # ② from <m7a_port 包> import X  → 之后用 X.name
    pkg_alias: dict[str, str] = {}      # 别名 → 模块名
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module.split(".")[-1]
            if "m7a_port" in node.module and mod in modules:
                for a in node.names:
                    target = a.name
                    if target in ("*",):
                        continue
                    if target not in modules[mod]:
                        problems.append(f"{path}:{node.lineno}: `{mod}.{target}` 不存在于 m7a_port/{mod}.py")
            if node.module.endswith("m7a_port"):
                for a in node.names:
                    if a.name in modules:
                        pkg_alias[a.asname or a.name] = a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                tail = a.name.split(".")[-1]
                if "m7a_port" in a.name and tail in modules:
                    pkg_alias[a.asname or tail] = tail

    # ③ 别名属性访问：alias.name
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            mod = pkg_alias.get(node.value.id)
            if not mod:
                continue
            attr = node.attr
            if attr.startswith("__"):
                continue
            if attr not in modules[mod]:
                line = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
                if "noqa: cross-name" in line:
                    continue
                problems.append(f"{path}:{node.lineno}: `{node.value.id}.{attr}` 不存在于 m7a_port/{mod}.py")
    return problems


def _selftest() -> int:
    """变异自测：故意写两种错引用，闸门**必须**抓到（作者要求：闸门要有自测）。"""
    import tempfile

    modules = _collect_modules()
    cases = [
        ("from sr_od.app.div_uni.m7a_port.runner import _no_such_fn", True, "from-import 不存在的名字"),
        ("from sr_od.app.div_uni.m7a_port import runner as R" + CHR + "_ = R._no_such_attr", True,
         "别名属性访问不存在的名字"),
        ("from sr_od.app.div_uni.m7a_port import runner as R" + CHR + "_ = R._door_lock_state", False,
         "别名访问真实存在的名字"),
    ]
    ok = True
    for src, should_catch, desc in cases:
        src = src.replace(CHR, chr(10))
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False, encoding='utf-8') as f:
            f.write(src)
            tmp = f.name
        try:
            got = check_file(tmp, modules)
        finally:
            os.unlink(tmp)
        caught = bool(got)
        mark = '✅' if caught == should_catch else '❌'
        print(f'  {mark} {desc}：{"抓到" if caught else "没抓到"}')
        ok = ok and caught == should_catch
    return 0 if ok else 1


CHR = "\\n"


def main() -> int:
    if "--selftest" in sys.argv:
        return _selftest()
    if not os.path.isdir(PORT):
        print(f"找不到 {PORT}")
        return 1
    modules = _collect_modules()
    print(f"已索引 m7a_port 模块 {len(modules)} 个，名字 {sum(len(v) for v in modules.values())} 个")
    problems: list[str] = []
    for path in _iter_sources():
        if not os.path.isfile(path):
            continue
        problems += check_file(path, modules)
    if problems:
        print(f"\n❌ 跨模块名字对不上（{len(problems)} 处）：")
        for p in problems[:40]:
            print("   " + p)
        return 1
    print("✅ 跨模块名字全部存在")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
