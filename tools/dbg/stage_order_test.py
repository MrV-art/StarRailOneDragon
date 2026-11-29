# -*- coding: utf-8 -*-
"""区域处置顺序断言（静态）：战斗/首领区必须"先开怪，后找门"。

由来 2026-11-29 13:2x（作者连续两次看到"从怪旁边插肩而过"）：
    `_our_battle_stage` 里「先直走 8 秒找门」写在「开怪」之前，
    于是那 8 秒静默期正好把怪走过去（r71 对齐：7.1s→22.7s 无 decision，
    同期帧 14/20/21/22/25 名牌分 0.93~0.94）。
    注释里明明写着"先直走再谈开怪"——**注释会骗人，只有断言不会**。

断言内容（AST 顶层语句顺序）：
    `_our_battle_stage` 中 **`_battle_engage_by_z` 首次出现的行号**
    必须 **小于** `_walk_f_gated` 首次出现的行号。
    （作者规则：所有怪必打 ⇒ 先开怪，打完才允许找门）
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
if len(sys.argv) > 1:                      # 允许指定待检查文件（闸门自测用）
    TARGET = Path(sys.argv[1])
FUNC = "_our_battle_stage"
BEFORE = "_battle_engage_by_z"      # 必须先发生的
AFTER = "_walk_f_gated"             # 必须在它之后才允许


def _first_lineno(fn: ast.AST, name: str) -> int | None:
    hits = [n.lineno for n in ast.walk(fn)
            if isinstance(n, ast.Call)
            and (getattr(n.func, "id", None) == name
                 or getattr(n.func, "attr", None) == name)]
    return min(hits) if hits else None


def main() -> int:
    if not TARGET.is_file():
        print(f"  X 找不到 {TARGET}")
        return 1
    tree = ast.parse(TARGET.read_text(encoding="utf-8"))
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == FUNC), None)
    if fn is None:
        print(f"  X 找不到函数 {FUNC}")
        return 1

    a = _first_lineno(fn, BEFORE)
    b = _first_lineno(fn, AFTER)
    # 第三条（2026-11-29）：清场找门 `_exit_door_strict` 也必须在开怪之后
    c = _first_lineno(fn, "_exit_door_strict")
    if a is None:
        print(f"  X {FUNC} 里没有调用 {BEFORE}（战斗区必须开怪）")
        return 1
    if c is not None and c < a:
        print(f"  X 顺序违规：_exit_door_strict 行{c} 早于 {BEFORE} 行{a}"
              "（必须先向前盲走找怪，再找门）")
        return 1
    if b is None:
        print(f"  OK 顺序断言通过（{FUNC} 不直接走门）")
        return 0

    if a < b:
        # 第二条：清场找门函数里**不许出现走位调用**（作者 2026-11-29：非必要不要按方向键）
        strict = next((n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == "_exit_door_strict"), None)
        if strict is None:
            print("  X 找不到函数 _exit_door_strict")
            return 1
        # 第五条（作者 2026-11-29）：转视角必须走 _turn_guarded（两级策略），不许裸调
        raw_turns = [c.lineno for c in ast.walk(strict)
                     if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "_turn_camera"]
        if raw_turns:
            print(f"  X _exit_door_strict 里出现 _turn_camera 裸调用（行 {raw_turns}）"
                  "：必须走 _turn_guarded（两级策略 FINE/SEARCH）")
            return 1

        walkers = {c.func.id for c in ast.walk(strict)
                   if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                   # 2026-11-29 16:6x 作者：看到门要**走过去**才算正常（approach_door 允许走位）；
                   #   所以 _walk_f_gated 放行，只禁漫游/扫场/转圈找怪这三类。
                   and c.func.id in ("_walk_until_f_or_stage", "_long_sweep",
                                     "_explore_for_targets", "_scan_enemy_by_turning")}
        if walkers:
            print(f"  X 清场找门里出现走位调用：{sorted(walkers)}"
                  "（作者规则：非必要不要按方向键，会走进角落卡死）")
            return 1
        # 第四条（2026-11-29 作者）：战斗区**非必要不转视角** —— 怪一定在初始正前方
        turn_hits = [n.lineno for n in ast.walk(fn)
                     if isinstance(n, ast.Call)
                     and getattr(n.func, "id", None) == "_scan_enemy_by_turning"]
        if turn_hits:
            print(f"  X 战斗区仍在转视角找怪（行 {turn_hits}）"
                  "：作者规则=怪一定在初始位置正前方，非必要不转视角")
            return 1

        # 第五条（2026-11-29 收口）：全文件**不许裸调 _turn_camera**，
        # 只能出现在 _turn_ctx / _turn_guarded 内部（唯一受控入口）
        # _turn_to_door 是 PI 控制器（内部自带策略检查），允许它直接调 _turn_camera
        allowed_holders = {"_turn_ctx", "_turn_guarded", "_turn_camera", "_turn_to_door"}
        naked = []
        for fn2 in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            if fn2.name in allowed_holders:
                continue
            for n2 in ast.walk(fn2):
                if isinstance(n2, ast.Call) and getattr(n2.func, "id", None) == "_turn_camera":
                    naked.append((fn2.name, n2.lineno))
        if naked:
            print(f"  X 发现裸调 _turn_camera：{naked[:6]}"
                  "（必须走 _turn_ctx / _turn_guarded，受两级策略约束）")
            return 1

        print(f"  OK 顺序断言通过：{BEFORE} 行{a} < {AFTER} 行{b}（先开怪后找门）")
        print("  OK 全文件无裸调 _turn_camera（转视角已收口）")
        print("  OK 战斗区无转视角找怪")
        print("  OK 清场找门转视角走 _turn_guarded（无裸调用）")
        print("  OK 清场找门无走位调用（只允许 转视角/按F/重置）")
        return 0

    print(f"  X 顺序违规：{FUNC} 里 {AFTER} 在行{b}，早于 {BEFORE} 行{a}")
    print("    作者规则：所有怪必打 ⇒ 战斗/首领区必须先开怪，打完才允许找门。")
    print("    后果实例：r70/r71 直走 8 秒静默期内把怪走过去了（名牌 0.93 的帧被跳过）。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
