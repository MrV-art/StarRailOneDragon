# -*- coding: utf-8 -*-
"""L9：**输入前台检查** —— 发按键/点击之前必须确保游戏在前台。

由来（2026-11-30 实测，作者当场看到"疯狂按 ESC"）：
  `_reset_position_closed` 里 10 处 `_send_key_raw(...)`，但
  **`_reset_position_closed` 和 `_send_key_raw` 内部都没有 `_ensure_foreground()`**
  ⇒ 焦点不在游戏时，ESC 发给了别的窗口；游戏没收到 ⇒ `kind` 一直是 `in_run`
  ⇒ 0.8 秒后再发一次 ⇒ 每 0.8 秒一次 ESC（用户看到的"疯狂按 ESC"）。

  `_turn_ctx`（转视角）里本来就有前台确认，所以转视角一直正常 —— 只有这条新链路漏了。

本闸门把"按键前必须先确认前台"变成机械检查：
  R1  凡是在 `m7a_port/` 里向系统发输入的函数（`_send_key_raw` / `_send_click_norm` /
      `_rel_move` / 任何直接调 `SendInput` 的函数），函数体内必须出现 `_ensure_foreground`
      （或者调用一个已经做过前台确认的包装）。
  R2  静态扫描：`ctypes` 的 `SendInput` 只允许出现在**这几个**输入函数里，
      别处出现 ⇒ FAIL（避免有人另开一条没有前台确认的输入通道）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"

#: 必须自己做前台确认的输入函数（函数名 → 允许的豁免理由，None 表示不允许豁免）
#: 真正向系统发输入的函数（都必须自己做前台确认；_ensure_foreground 例外：它自身就是前台确认）
INPUT_FUNCS = ("_send_key_raw", "_send_click_norm", "_rel_move", "_sendinput_click", "_rel_drag")
SELF_EXEMPT = ("_ensure_foreground",)


def _func_bodies(src: str) -> dict[str, str]:
    """粗略抓取模块级/嵌套函数体：`def name(...)` 到下一个同缩进 `def`。"""
    out: dict[str, str] = {}
    lines = src.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)def (\w+)\(", lines[i])
        if not m:
            i += 1
            continue
        indent, name = m.group(1), m.group(2)
        body = [lines[i]]
        j = i + 1
        while j < len(lines):
            if re.match(rf"^{indent}def \w+\(", lines[j]):
                break
            body.append(lines[j])
            j += 1
        out.setdefault(name, "\n".join(body))
        i = j
    return out


def main() -> int:
    bad: list[str] = []
    for path in sorted(TARGET.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        funcs = _func_bodies(src)

        # R1：输入函数必须自己确认前台
        for name in INPUT_FUNCS:
            body = funcs.get(name)
            if body is None:
                continue
            if "_ensure_foreground" not in body:
                bad.append(f"{path.name}::{name}() 发输入前没有 _ensure_foreground()")

        # R2：SendInput 只允许出现在输入函数里
        for i, ln in enumerate(src.splitlines(), 1):
            # 只统计**真正的调用**（注释/文档里出现的 "SendInput" 不算）
            if not re.search(r"SendInput\s*\(", ln) or ln.strip().startswith("#"):
                continue
            owner = None
            for name, body in funcs.items():
                if ln in body:
                    owner = name
                    break
            if owner not in INPUT_FUNCS + SELF_EXEMPT:
                bad.append(f"{path.name}:{i} SendInput 出现在 {owner or '模块顶层'}（应在 {INPUT_FUNCS}）")

    if bad:
        for b in bad:
            print(f"  X {b}")
        print("  结果：FAIL")
        print("  原因：焦点不在游戏时发键 = 游戏收不到，表现为'疯狂按键'（r111/r112 实测）")
        return 1
    print("  OK 所有输入函数都先确认前台，且 SendInput 只在输入函数里")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
