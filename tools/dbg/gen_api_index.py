# -*- coding: utf-8 -*-
"""生成**函数目录**（docs/函数目录.md）—— 解决"已有实现没找到、又重写一遍"。

作者 2026-11-30 要求：M1 自动生成 + M2 挂 pre-commit 自动刷新。

做法：用 AST 扫指定目录，导出每个函数的
  · 名称 / 参数 / 一句话说明（docstring 首行）/ 文件:行号 / 是否公开
并按**功能关键词**分组（检测 / 转向 / 输入 / 状态机 / 事件 / 门 / F 白名单 / 跟踪 / 其它）。

用法：
    python tools/dbg/gen_api_index.py            # 生成/覆盖 docs/函数目录.md
    python tools/dbg/gen_api_index.py --check    # 只检查是否需要更新（pre-commit 用）
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "函数目录.md"
SCAN = [
    ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port",
    ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_compat",
    ROOT / "tools" / "dbg",
]
SKIP_DIRS = {"__pycache__", "asud", "assets", "debug"}

#: 功能分组的判定顺序（先命中先归组）
GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ("状态机 / 界面判定", ("_screen_kind", "state", "pause", "reset_position", "ensure_ready",
                     "leave_and_rejoin", "login", "reward_panel", "phone_menu", "guide")),
    ("转向 / 居中", ("turn", "rotate", "dx_for_want", "camera", "rel_move", "center")),
    ("输入 / 按键", ("press_f", "key", "click", "send_", "foreground", "release")),
    ("F 白名单 / 交互判据", ("should_press_f", "F_PRESS_WHITELIST", "f_whitelist")),
    ("目标跟踪", ("tracker", "kalman", "predict", "observe", "fingerprint", "fp")),
    ("事件 / 门检测", ("event", "door", "box", "shell", "template", "find_")),
    ("封板 / 收据 / 判据", ("receipt", "decide", "judge", "gate", "closed_loop")),
    ("工具 / 调试", ("dbg", "step_", "record", "replay", "hud", "gen_", "check_")),
]


def _one_line(doc: str | None) -> str:
    if not doc:
        return ""
    for ln in doc.strip().splitlines():
        ln = ln.strip()
        if ln and not ln.startswith(":"):
            return ln[:76]
    return ""


def _iter_funcs(path: Path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
            args += [f"*{a.arg}" for a in node.args.kwonlyargs]
            if node.args.vararg:
                args.append("*" + node.args.vararg.arg)
            if node.args.kwarg:
                args.append("**" + node.args.kwarg.arg)
            yield node, args


def _group_of(name: str, doc: str) -> str:
    hay = (name + " " + doc).lower()
    for title, kws in GROUPS:
        if any(k.lower() in hay for k in kws):
            return title
    return "其它"


def build() -> str:
    rows: dict[str, list[tuple[str, str, str, str]]] = {t: [] for t, _ in GROUPS}
    rows["其它"] = []
    for base in SCAN:
        if not base.exists():
            continue
        for f in sorted(base.rglob("*.py")):
            if any(part in SKIP_DIRS for part in f.parts):
                continue
            for node, args in _iter_funcs(f):
                doc = _one_line(ast.get_docstring(node))
                rel = f.relative_to(ROOT).as_posix()
                rows[_group_of(node.name, doc)].append(
                    (node.name, doc or "—", ", ".join(args[:5]) or "—", f"{rel}:{node.lineno}"))

    lines = ["# 函数目录（自动生成，勿手改）", "",
             "> 生成：`python tools/dbg/gen_api_index.py`；pre-commit 会自动刷新。",
             "> **动手写新函数前先在这里 grep** —— 已存在就直接复用，别再造一遍。", ""]
    total = 0
    for title, _kws in GROUPS:
        items = rows.get(title) or []
        if not items:
            continue
        total += len(items)
        lines.append(f"## {title}（{len(items)}）")
        lines.append("")
        lines.append("| 函数 | 说明 | 参数 | 位置 |")
        lines.append("|---|---|---|---|")
        for name, doc, args, loc in items:
            lines.append(f"| `{name}` | {doc} | `{args}` | `{loc}` |")
        lines.append("")
    items = rows.get("其它") or []
    if items:
        total += len(items)
        lines.append(f"## 其它（{len(items)}）")
        lines.append("")
        lines.append("| 函数 | 说明 | 参数 | 位置 |")
        lines.append("|---|---|---|---|")
        for name, doc, args, loc in items:
            lines.append(f"| `{name}` | {doc} | `{args}` | `{loc}` |")
    lines.insert(3, f"（共 {total} 个函数）")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只检查是否需要更新")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    text = build()
    if args.check:
        cur = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if cur != text:
            print("  函数目录已过期 ⇒ 请运行 python tools/dbg/gen_api_index.py")
            return 1
        print("  函数目录是最新的")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    # ★ 2026-11-30：**内容没变就不写盘**。pre-commit 会因为"hook 修改了文件"判失败，
    #   而这道 hook 每次提交都跑 ⇒ 必须幂等（实测两次哈希一致，但原子写仍会改 mtime）。
    cur = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
    n = text.count("\n| `")
    if cur == text:
        print(f"  函数目录已是最新（约 {n} 个函数，未写盘）")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"  已生成 {OUT}（约 {n} 个函数）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
