# -*- coding: utf-8 -*-
"""静态闸门 #22 ~ #24（作者 2026-12-02 要求"必须要查清楚，并且建立护栏，我才敢用"）。

三个**真实踩过的坑**，每个都对应一条机械检查：

#22 阶段行缓存安全（cache-safety）
    由来：15:58 按 F 后事件面板**确实弹出来了**，但 `_press_f_series` 的等待循环
    每轮读 `_stage_key()` 都被 0.8 秒缓存命中 ⇒ 读到的是"按 F 之前"的旧值 ⇒
    判"7 秒内没有任何变化" ⇒ 返回 False。
    规则：任何 `while` / `for` **等待循环**里读 `_stage_text()` / `_stage_key()`，
          循环体内必须出现 `_stage_invalidate()`。

#23 事件区判据唯一（event-area-literal）
    由来：`plan_step.py` 手写了三个事件区字面量（不含「异常」）⇒
    预演报"区域='异常' 非事件区"，与 flow 相反。
    规则：除 `runner.EVENT_AREA_TYPES` 定义行外，全仓不许再出现
          同时包含"事件"和"奖励"和"遭遇"的字符串元组字面量。

#24 F 按键闭环可验证（press-f-closed-loop）
    由来：按 F 未生效时函数返回 False 就结束，调用方无法区分"按了没反应"和"没按"。
    规则：`_press_f_series` 函数体内必须出现 `_stage_invalidate`（每轮重读），
          且必须出现具名失败常量 `PRESS_F_NO_EFFECT`。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TOOLS = ROOT / "tools"

STAGE_READERS = {"_stage_text", "_stage_key"}
INVALIDATOR = "_stage_invalidate"
EVENT_WORDS = {"事件", "奖励", "遭遇"}


def iter_py(base: Path):
    for p in base.rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        yield p


def check_cache_safety() -> list[str]:
    """#22 禁止阶段行**时间缓存**（唯一正确的复用方式是显式传参 `_stage_key(txt=...)`）。

    实测代价：曾加 0.8 秒缓存 ⇒ 21 处"等待阶段行变化"的循环全被毒化
    （按 F 后等面板出现永远判失败）。所以这里不是"要求循环里作废缓存"，
    而是**根上不许有缓存**。
    """
    bad = []
    for p in iter_py(SRC):
        text = p.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            if "_STAGE_CACHE" in line:
                bad.append(f"{p.relative_to(ROOT)}:{i} 出现了阶段行时间缓存 _STAGE_CACHE")
    return bad


def check_event_area_literal() -> list[str]:
    bad = []
    for base in (SRC, TOOLS):
        for p in iter_py(base):
            if p.name == "safety_gate.py":      # 本闸门文档串里会引用这些字面量
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            if "EVENT_AREA_TYPES" in text and p.name == "runner.py":
                # 允许定义行本身
                pass
            if "asud" in p.parts:          # M7A 原样搬运的第三方代码，不改造
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if "EVENT_AREA_TYPES" in line or "AREA_TYPES =" in line:
                    continue
                if all(w in line for w in EVENT_WORDS) and ("(" in line or "[" in line):
                    bad.append(f"{p.relative_to(ROOT)}:{i} 手写事件区元组：{line.strip()[:80]}")
    return bad


def check_press_f() -> list[str]:
    bad = []
    target = SRC / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
    text = target.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [f"runner.py 语法错误：{e}"]
    found = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_press_f_series":
            found = node
            break
    if found is None:
        return ["找不到 `_press_f_series`（F 按键闭环的唯一实现）"]
    body = ast.get_source_segment(text, found) or ""
    if INVALIDATOR not in body:
        bad.append("`_press_f_series` 里没有 `_stage_invalidate()`（等待循环会读到缓存旧值）")
    if "PRESS_F_NO_EFFECT" not in body:
        bad.append("`_press_f_series` 里没有具名失败 `PRESS_F_NO_EFFECT`（调用方无法区分按了没反应/没按）")
    return bad


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    fails = 0
    for title, fn in (("#22 阶段行缓存安全", check_cache_safety),
                      ("#23 事件区判据唯一", check_event_area_literal),
                      ("#24 F 按键闭环", check_press_f)):
        errs = fn()
        if errs:
            print(f"  ✗ {title}：{len(errs)} 处")
            for e in errs:
                print(f"      {e}")
            fails += 1
        else:
            print(f"  ✓ {title}")
    if fails:
        print(f"  结果：FAIL（{fails} 项）")
        return 1
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
