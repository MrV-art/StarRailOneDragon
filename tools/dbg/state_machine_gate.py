# -*- coding: utf-8 -*-
"""闸门 ㉕：**「是否在局内」只能由状态机回答**（作者 2026-12-13 要求）。

## 为什么需要它（真事故）

2026-12-13 15:0x（P0 影子跑，`verify1.log`）：
    脚本在**大世界/手机菜单**里仍然执行了「清区域 → 重置位置 → 按 ESC 找暂离」，
    连按 4 次 ESC 报「试了 3 次仍打不开暂停面板」——因为大世界的 ESC 打开的是**手机菜单**，
    根本没有「暂离」。

根因不是某个 if 写错，而是结构性的：`run()` 里 `clear_area()` 是**兜底分支**
（15 个 `if state == ...` 都没认领就掉进去），于是 `menu` / `world` / `guide`
这些**非局内**状态也会进来清区域。

作者原话：「这个我觉得是不是可以还是交给状态机来判断」⇒ 本闸门保证：
「是否在局内」这件事**只由 `ui_flow.IN_AREA_STATES` 这张状态表回答**，
不许在动作函数里再长第二套判据。

## 检查 4 条

1. `div_uni_auto.py` 里每个 `clear_area(` 调用点，**上方 25 行内**必须出现
   `IN_AREA_STATES` / `is_in_area_state(` / `_in_area_now(` 守卫（不许裸兜底）；
2. `_v4_clear_by_kind` 函数体内**不许**出现 `is_in_run(` / `detect_state(`
   （防"动作函数自己判界面"的第二套实现）；
3. `IN_AREA_STATES` 里每个名字，必须真实存在于 `ui_flow.STEPS ∪ EXIT` 的状态名里
   （状态名是**字符串**，ruff 抓不到写错的状态名 —— 这条专治今天 `door_state` 那类错）；
4. `IN_AREA_STATES ⊆ EXIT 的状态名`（局内状态不该出现在进场表里）。

已知豁免：`# noqa: state-machine` 的行。

退出码：0 = 通过；1 = 违规（打印 文件:行 + 原因）。
"""
from __future__ import annotations

import ast
import io
import os
import re
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UI_FLOW = os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "ui_flow.py")
LEGACY = os.path.join(REPO, "src", "sr_od", "app", "div_uni", "div_uni_auto.py")
GUARD_WINDOW = 25          # clear_area 上方多少行内必须出现守卫


def _read(path: str) -> str:
    return io.open(path, encoding="utf-8", errors="replace").read()


def _ui_states() -> tuple[set[str], set[str]]:
    """从 ui_flow 解析 STEPS / EXIT 两张表里的状态名。"""
    src = _read(UI_FLOW)
    tree = ast.parse(src)

    def _table(name: str) -> list[str]:
        for node in tree.body:
            targets = []
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
                value = node.value
            elif isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                value = node.value
            else:
                continue
            if name not in targets or not isinstance(value, (ast.Tuple, ast.List)):
                continue
            out = []
            for elt in value.elts:
                if isinstance(elt, ast.Tuple) and elt.elts and isinstance(elt.elts[0], ast.Constant):
                    out.append(str(elt.elts[0].value))
            return out
        return []

    return set(_table("STEPS")), set(_table("EXIT"))


def _in_area_states() -> list[str]:
    src = _read(UI_FLOW)
    m = re.search(r"^IN_AREA_STATES\s*(?::[^=]+)?=\s*\((.*?)\)", src, re.S | re.M)
    if not m:
        return []
    return re.findall(r"[\"']([a-z_]+)[\"']", m.group(1))


def _func_span(src: str, name: str):
    """返回函数体的 (起行, 止行)（1 基）。"""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node.lineno, node.end_lineno
    return None


def check() -> list[str]:
    problems: list[str] = []
    steps, exit_states = _ui_states()
    in_area = _in_area_states()

    # ---- ③④ 状态名必须真实存在，且属于 EXIT ----
    if not in_area:
        problems.append(f"{UI_FLOW}: 找不到 IN_AREA_STATES 定义")
    known = steps | exit_states
    for name in in_area:
        if name not in known:
            problems.append(
                f"{UI_FLOW}: IN_AREA_STATES 里的 {name!r} 不是 STEPS/EXIT 里的状态名"
                f"（可用：{sorted(known)}）")
        elif name not in exit_states:
            problems.append(
                f"{UI_FLOW}: IN_AREA_STATES 里的 {name!r} 不在 EXIT 表（局内状态应在退场表）")

    # ---- ① clear_area 调用必须有状态机守卫 ----
    # ★ G6-3（2026-12-16）：旧路径 `div_uni_auto.py` 已退役（app 切 _our_loop）。
    #   文件还在 → 照旧检查 ①②；文件删了 → 只留 ③④（ui_flow 状态表），不再因缺文件报错。
    if not os.path.isfile(LEGACY):
        return problems

    legacy_src = _read(LEGACY)
    lines = legacy_src.splitlines()
    hits = 0
    for i, line in enumerate(lines):
        if "clear_area(" not in line or line.lstrip().startswith("#"):
            continue
        if "def clear_area" in line:
            continue
        hits += 1
        start = max(0, i - GUARD_WINDOW)
        window = "\n".join(lines[start:i + 1])
        guarded = any(k in window for k in ("IN_AREA_STATES", "is_in_area_state(", "_in_area_now("))
        if (not guarded) or "noqa: state-machine" in line:
            problems.append(
                f"{LEGACY}:{i + 1}: clear_area( 调用前 {GUARD_WINDOW} 行内没有 "
                f"状态机守卫（『是否在局内』必须由状态机回答）")
    if hits == 0:
        problems.append(f"{LEGACY}: 一处 clear_area( 调用都没找到（闸门失效，请检查）")

    # ---- ② 动作函数不许自己判界面 ----
    span = _func_span(legacy_src, "_v4_clear_by_kind")
    if span:
        a, b = span
        body_lines = lines[a - 1:b]
        for bad in ("is_in_run(", "detect_state("):
            # 逐行看：该行或上一行带 `noqa: state-machine` 视为已豁免（附理由）
            bad_hits = []
            for idx, ln in enumerate(body_lines):
                if bad not in ln:
                    continue
                prev = body_lines[idx - 1] if idx else ""
                if "noqa: state-machine" in ln or "noqa: state-machine" in prev:
                    continue
                bad_hits.append(ln.strip()[:60])
            if bad_hits:
                problems.append(
                    f"{LEGACY}:{a}: _v4_clear_by_kind 里出现 {bad} —— "
                    f"动作函数不许自己判界面（第二套判据）：{bad_hits[:3]}")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("❌ 状态机唯一判据（㉕）未通过：")
        for p in problems:
            print("   " + p)
        return 1
    print("✅ 状态机唯一判据（㉕）：在局内判定只走 ui_flow.IN_AREA_STATES")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
