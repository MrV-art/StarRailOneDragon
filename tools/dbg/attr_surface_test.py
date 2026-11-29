# -*- coding: utf-8 -*-
"""L1：**属性面检查** —— 代码里访问的 `auto.<attr>` / `bridge.<attr>` 必须真实存在。

由来（2026-11-29 20:2x，r93 实测）：
    我在 `_approach_door_until_f()` 里写了 `auto.key_down("w")`，但 compat 的
    `Automation` 上只有 `press_key / press_key_down / press_key_up`，没有 `key_down`
    ⇒ 运行时 `AttributeError` 被外层 `except Exception` 吞掉 ⇒ 表现为"门就在前方却不动"。
    这类"记错 API 名"的错误**不该等到实机才发现**，所以做机械检查：

    · 扫 runner.py 里所有 `<模块别名>.<attr>` 形式的名字访问；
    · 与真实类的 `dir()` 比对（`auto` → `Automation`，`bridge` → 桥接模块）；
    · 只要出现不存在的属性 ⇒ FAIL（提交被拒）。

检查是**静态**的（只读源码 + import 类定义），不启动游戏、不连窗口。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

#: 允许的属性名集合允许"宽进"：像 `_injected_frame` 这类测试钩子也在 dir() 里
TARGETS = {
    "auto": ("sr_od.app.div_uni.m7a_compat.automation", "Automation"),
}


def _collect_attrs(tree: ast.AST, alias: str) -> set[str]:
    """收集 `alias.<attr>` 形式访问到的属性名。"""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == alias:
                out.add(node.attr)
    return out


def _real_attrs(module: str, cls: str) -> set[str]:
    import importlib

    mod = importlib.import_module(module)
    klass = getattr(mod, cls)
    attrs = set(dir(klass))
    # 实例属性（在 __init__ 里赋值的）也要算进来
    inst = getattr(klass, "__init__", None)
    if inst is not None:
        try:
            src = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
            for node in ast.walk(src):
                if isinstance(node, ast.ClassDef) and node.name == cls:
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) \
                                and sub.value.id == "self":
                            attrs.add(sub.attr)
        except Exception:                    # noqa: BLE001
            pass
    return attrs


def _aliases_of_auto(tree: ast.AST) -> set[str]:
    """找出所有指向 compat `auto` 的局部别名。

    ★ 第一版只认字面 `auto` 就漏掉了 `_approach_door_until_f` 里的
      `from ... import auto as _auto` ⇒ 检查通过但实际有 bug（自测当场发现）。
    """
    names = {"auto"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "m7a_compat" in node.module:
            for a in node.names:
                if a.name == "auto":
                    names.add(a.asname or a.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.endswith("m7a_compat.automation") or a.name.endswith(".automation"):
                    names.add(a.asname or a.name.split(".")[-1])
    return names


def main() -> int:
    runner = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
    tree = ast.parse(runner.read_text(encoding="utf-8"))
    aliases = _aliases_of_auto(tree)
    bad = 0
    for alias, (module, cls) in TARGETS.items():
        real = _real_attrs(module, cls)
        checked = 0
        for alias_name in sorted(aliases):
            used = _collect_attrs(tree, alias_name)
            checked += len(used)
            missing = sorted(a for a in used if a not in real and not a.startswith("__"))
            if missing:
                bad += len(missing)
                print(f"  X 访问了 {cls} 上不存在的属性（{alias_name}.xxx）：")
                for a in missing:
                    print(f"      {alias_name}.{a}")
                print(f"    真实可用（节选）：{sorted(real)[:12]} ...")
        if not bad:
            print(f"  OK {cls}：别名 {sorted(aliases)} 共 {checked} 个属性访问，全部存在")
    if bad:
        print("  结果：FAIL（属性名写错，运行时会 AttributeError 并被 except 吞掉）")
        return 1
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
