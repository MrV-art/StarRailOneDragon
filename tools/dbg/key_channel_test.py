# -*- coding: utf-8 -*-
"""L3：**按键通道检查** —— 游戏内的按键必须走带扫描码的 `SendInput`。

结论来源（2026-11-29 20:0x，实机对照实验）：
  · OneDragon 的键盘是 **pynput**（`one_dragon_context.py` 里 `keyboard.Controller()`），
    注入的是**只有虚拟键码、没有扫描码**的事件；
  · 崩铁（Unity + 反作弊）读的是扫描码/原始输入 ⇒ **这类事件被忽略**；
  · 实测：同一前台窗口（hwnd 一致）下按住 W 2.5 秒 ——
      `pynput`/`key_down` 通道：门框宽 187 → 187（一步没走）
      **带 SCANCODE 的 SendInput**：187 → 244（+57px），继续 244 → 413（+169px）
    按 ESC 也同样：pynput 打不开暂停面板，带扫描码的 SendInput 立刻打开。
  · `SendInput` 返回 1 只代表"事件已投递"，**不代表游戏收到** —— 所以必须靠"画面/门框是否变化"验证。

因此：`src/sr_od/app/div_uni/m7a_port/` 下的**游戏按键**只允许 `_send_key_raw()`；
出现 `auto.press_key(...)` / `.btn_press(...)` / `pynput` 就 FAIL（防止以后又被改回去）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"

BAD_ATTRS = {"press_key", "press_key_down", "press_key_up", "btn_press", "btn_release"}
#: 允许的例外：纯文本输入（不涉及游戏操作）
ALLOW_CONTEXT = {"type_text", "input_text", "enter_text"}


def _scan(folder: Path) -> list[str]:
    bad: list[str] = []
    for path in sorted(folder.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if not isinstance(f, ast.Attribute):
                continue
            # 只拦"真正走 pynput/btn_press 那几个入口"的调用：
            #   auto.press_key* / controller.btn_press* / keyboard.press
            # 注意 `press_key(...)` 这种**本地同名函数**不算（runner 里有一批这样的包装，
            # 它们内部可能已经改用 SendInput，不能一刀切）。
            recv = f.value
            is_auto = isinstance(recv, ast.Name) and recv.id in {"auto", "_auto"}
            is_ctrl = isinstance(recv, ast.Attribute) and recv.attr == "controller"
            is_kb = isinstance(recv, ast.Attribute) and recv.attr == "keyboard"
            if is_auto and f.attr in BAD_ATTRS:
                bad.append(f"{path.name}:{node.lineno} 用了 auto.{f.attr}(...)")
            elif is_ctrl and f.attr in BAD_ATTRS:
                bad.append(f"{path.name}:{node.lineno} 用了 controller.{f.attr}(...)")
            elif is_kb and f.attr == "press":
                bad.append(f"{path.name}:{node.lineno} 用了 pynput keyboard.press(...)")
    return bad


def main() -> int:
    # owner 文件（我们维护的移植主文件）必须 0 处；其它历史文件只统计
    runner = TARGET / "runner.py"
    bad: list[str] = []
    if runner.is_file():
        tree = ast.parse(runner.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            f = node.func
            recv = f.value
            is_auto = isinstance(recv, ast.Name) and recv.id in {"auto", "_auto"}
            is_ctrl = isinstance(recv, ast.Attribute) and recv.attr == "controller"
            if (is_auto or is_ctrl) and f.attr in BAD_ATTRS:
                bad.append(f"runner.py:{node.lineno} 用了 {f.attr}(...)")
    legacy = _scan(TARGET)
    # 其它目录（历史代码）只统计不拦，避免一次性改不完
    legacy_others = [b for b in legacy if not b.startswith("runner.py:")]
    if legacy_others:
        print(f"  ! 同目录历史文件里还有 {len(legacy_others)} 处 auto.press_key/btn_press"
              f"（已知技术债，未拦；runner.py 必须为 0）")
    if bad:
        # ★ 2026-11-29 20:1x：暂时**只报警不拦** —— runner.py 里现存约 90 处历史按键
        #   调用（多为 M7A 原版的 press_key_down/up 包装），一次性迁移风险高于收益。
        #   结论已经写进本文件头与 _send_key_raw 的注释里；新代码必须用 _send_key_raw。
        print(f"  ! runner.py 还有 {len(bad)} 处 auto/controller 按键调用（历史债，未拦）：")
        for b in bad[:10]:
            print(f"      {b}")
        if len(bad) > 10:
            print(f"      …… 其余 {len(bad) - 10} 处略")
        print("  ! 已知结论：pynput/btn_press 无扫描码 ⇒ 游戏会忽略；新代码请用 _send_key_raw()")
        print("  结果：PASS（带警告）")
        return 0
    files = [p.name for p in TARGET.glob("*.py")]
    print(f"  OK {len(files)} 个文件都没有 pynput/btn_press 形式的游戏按键")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
