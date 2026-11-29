# -*- coding: utf-8 -*-
"""热循环延迟审计（静态）：热循环里不许调用「已知很贵」的函数。

由来 2026-11-29 13:1x（作者两次看到「一直往前走」之后）：
    `_see_enemy(fast_only=True)` 被放进 `_battle_engage_by_z` 的走位循环
    （`while ...: sleep(0.1)`）——它内部会掉进两级 OCR（180~1800ms）。
    结果 3 秒的走位窗口里只查了 1~2 次，17 秒没有任何 decision 日志，
    名牌在屏幕上出现过 11 帧（0.94~0.97）却全部错过。

  这类问题 ruff 查不出（语法合法）、子智能体也查不出（不知道每函数耗时量级），
  只有「把耗时当作类型」来做静态检查才抓得到。

规则：
  · 判定「热循环」：`while`/`for` 循环体里出现 `sleep(x)` 且 x <= 0.3（常量），
    或 `time.sleep(x)` 同理 —— 说明作者本意是"高频轮询"。
  · 热循环体内出现 COSTLY 里的函数调用 ⇒ ERROR。
  · 允许的廉价调用见 CHEAP（其余未列出的不报，避免噪音）。
"""

from __future__ import annotations

import ast
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if len(sys.argv) > 1:                      # 允许指定待检查文件（闸门自测用）
    TARGET = Path(sys.argv[1])

#: 已知昂贵（实测量级）：放进热循环必然把采样率打到 1 次/秒以下
COSTLY = {
    "perform_ocr": "全屏/裁剪 OCR 180~1600ms",
    "get_single_line_text": "单行 OCR ≈200~1200ms",
    "_find_text_pos": "内部各跑一次 OCR",
    "_see_enemy_ocr": "两级 OCR ≈180~830ms",
    "_see_enemy": "模板+OCR 兜底 ≈100~1800ms",
    "_check_divergent_z": "内部走 OCR 路径 ≈100~1800ms",
    "_probe_enemy_by_z": "按 Z + 两次 OCR ≈4400ms",
    "_wait_battle_end": "长循环",
    "_handle_event_ui": "翻页循环",
    "_handle_choice_page": "选择页循环",
    "_is_station_select": "OCR 判定",
    "_choice_page_title": "OCR 判定",
    "_dismiss_panel_verified": "OCR 验证",
    "_walk_f_gated": "按住 W 走 N 秒",
    "_walk_until_f_or_stage": "按住 W 走 N 秒",
    "_battle_engage_by_z": "开怪整轮",
    "_reset_position_closed": "重置 20~26s",
}

#: 热循环里用它们是安全的（≈0.001~20ms）
CHEAP = {
    "_see_enemy_fast", "_screen_sig", "_sig_diff", "_band_bright_ratio",
    "_f_prompt", "_prompt_label", "_should_press_f", "_stage_key",
    "monotonic", "perf_counter", "sleep", "append", "len", "int", "float",
}

HOT_SLEEP = 0.3  # 秒；<= 该值的 sleep 视为"高频轮询"


def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _sleep_value(loop: ast.AST) -> float | None:
    """循环体里最小的常量 sleep 值。"""
    vals: list[float] = []
    for n in ast.walk(loop):
        if not isinstance(n, ast.Call) or _call_name(n) != "sleep":
            continue
        if not n.args:
            continue
        a = n.args[0]
        if isinstance(a, ast.Constant) and isinstance(a.value, (int, float)):
            vals.append(float(a.value))
    return min(vals) if vals else None


def main() -> int:
    if not TARGET.is_file():
        print(f"  X 找不到 {TARGET}")
        return 1
    src = TARGET.read_text(encoding="utf-8")
    tree = ast.parse(src)
    problems: list[tuple[str, int, str, str]] = []

    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        # 只把 **while** 循环当「高频轮询」（for 循环通常是'重试 N 轮'，每轮本来就慢）
        for loop in [n for n in ast.walk(fn) if isinstance(n, ast.While)]:
            sv = _sleep_value(loop)
            if sv is None or sv > HOT_SLEEP:
                continue
            # 豁免标记：循环体内任意一行写了 `latency-ok:` 就跳过（人工声明这是重试循环）
            lo = min(getattr(n, "lineno", 10**9) for n in ast.walk(loop))
            hi = max(getattr(n, "end_lineno", 0) or 0 for n in ast.walk(loop))
            body_txt = "\n".join(src.splitlines()[max(0, lo - 1):hi])
            if "latency-ok" in body_txt:
                continue
            seen: set[str] = set()
            for n in ast.walk(loop):
                if not isinstance(n, ast.Call):
                    continue
                nm = _call_name(n)
                if nm in COSTLY and nm not in seen:
                    seen.add(nm)
                    problems.append((fn.name, n.lineno, nm, COSTLY[nm]))

    if problems:
        print("  ==== 热循环里有昂贵调用（ERROR）====")
        for fname, line, nm, why in problems:
            print(f"   {fname}() 行{line} 调用 {nm}（{why}）")
        print(f"  共 {len(problems)} 处 ⇒ 采样率会被打到 1 次/秒以下")
        return 1

    print("  OK 热循环延迟审计通过（无昂贵调用）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
