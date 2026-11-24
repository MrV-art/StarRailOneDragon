#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""check_integrity —— 移植代码的"函数完整性自检"，提交前必跑。

为什么需要
----------
2026-11-24 一晚内，我两次用「按位置拼接」改 `runner.py`，把整段函数**静默删除**：

* `_face_door`（走门对齐）
* `_our_stage_finish`（区域收尾）

两次都是**改完不报错、运行时才 AttributeError**，白烧了实机时间。
本工具把这些函数名写死成清单，任何一次改动后跑一遍就知道有没有丢东西；
还会顺手编译所有 vendored 模块、检查关键常量（裁剪/模板路径）是否仍是"标准帧形态"。

用法::

    python tools\\check_integrity.py            # 只看报告
    python tools\\check_integrity.py --strict   # 有缺失就返回非 0（CI/提交前用）
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "src"
sys.path.insert(0, str(SRC))

# ---------------------------------------------------------------------------
# 清单：runner.py 必须存在的模块级函数（名字即契约）
RUNNER_FUNCS = [
    # 入口与收尾
    "ensure_ready", "_our_re_enter",
    # 识图与输入基础设施
    "_screen_sig", "_sig_diff", "_see_enemy", "_walk", "_strafe", "_turn_camera",
    "_scan_enemy_by_turning", "_approach_and_attack", "_wait_battle_end",
    # 阶段识别（标准帧 OCR）
    "_stage_text", "_stage_key",
    # 门与 F 交互
    "_door_box", "_door_icon", "_f_prompt", "_press_f_series", "_f_prompt_stable",
    "_walk_until_f_or_stage", "_turn_to_door", "_walk_into_door",
    # 区域流程
    "_ours_advance_after_battle", "_our_battle_stage", "_dismiss_panels",
    "_explore_for_targets", "_long_sweep", "_our_event_stage", "_our_stage_finish",
    # 主循环与对外入口
    "_our_loop", "run_divergent_universe", "dry_run",
]

# 入口模块必须存在的函数
ENTRY_FUNCS = [
    "_seen", "_click_text", "_click_std", "_open_pause_panel",
    "clear_settlement_pages", "settle_current_run", "resume_to_mode_select",
    "leave_current_run", "navigate_to_mode_select", "navigate_to_mode_select_mode",
    "install_entry_hook",
]

# 必须能被导入的模块（相对 src 的模块名）
MODULES = [
    "sr_od.app.div_uni.m7a_port.runner",
    "sr_od.app.div_uni.m7a_port.entry",
    "sr_od.app.div_uni.m7a_port.divergent_universe",
    "sr_od.app.div_uni.m7a_compat.screenshot",
    "sr_od.app.div_uni.m7a_compat.screen",
    "sr_od.app.div_uni.m7a_compat.automation",
    "sr_od.app.div_uni.m7a_compat.one_dragon_bridge",
]

# 关键常量：值与"标准帧形态"的期望（比例制，1920x1080 为基准）
EXPECTED_CROPS = {
    "DOOR_F_CROP": (0.5615, 0.5509, 0.0193, 0.0343),      # (1078,595,37,37)/1920x1080
    "DOOR_ICON_CROP": (0.5969, 0.5417, 0.0297, 0.0528),   # (1146,585,57,57)
    "STAGE_CROP": (0.0172, 0.0481, 0.0354, 0.0556),       # (33,52,68,60)
}
CROP_TOL = 0.004        # 允许 0.4% 的偏差（约 8px）


def _import(name: str):
    try:
        return importlib.import_module(name), None
    except Exception as exc:                       # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def main() -> int:
    ap = argparse.ArgumentParser(description="移植代码完整性自检")
    ap.add_argument("--strict", action="store_true", help="有缺失返回非 0")
    args = ap.parse_args()

    problems: list[str] = []
    print("=" * 68)
    print("  移植代码完整性自检")
    print("=" * 68)

    # ① 模块可导入
    print("\n[1] 模块导入")
    mods = {}
    for name in MODULES:
        mod, err = _import(name)
        if err:
            print(f"  ✗ {name}\n      {err}")
            problems.append(f"导入失败 {name}")
        else:
            print(f"  ✓ {name}")
            mods[name] = mod

    # ② 函数清单
    print("\n[2] 函数清单")
    runner = mods.get("sr_od.app.div_uni.m7a_port.runner")
    if runner is not None:
        missing = [n for n in RUNNER_FUNCS if not hasattr(runner, n)]
        print(f"  runner.py: {len(RUNNER_FUNCS) - len(missing)}/{len(RUNNER_FUNCS)} 齐全")
        if missing:
            print(f"  ✗ 缺失: {missing}")
            problems.append(f"runner 缺函数 {missing}")
    entry = mods.get("sr_od.app.div_uni.m7a_port.entry")
    if entry is not None:
        missing = [n for n in ENTRY_FUNCS if not hasattr(entry, n)]
        print(f"  entry.py : {len(ENTRY_FUNCS) - len(missing)}/{len(ENTRY_FUNCS)} 齐全")
        if missing:
            print(f"  ✗ 缺失: {missing}")
            problems.append(f"entry 缺函数 {missing}")

    # ③ 关键裁剪常量
    print("\n[3] 关键裁剪常量（标准帧形态）")
    if runner is not None:
        for cname, expect in EXPECTED_CROPS.items():
            actual = getattr(runner, cname, None)
            if actual is None:
                print(f"  ✗ 找不到 {cname}")
                problems.append(f"缺常量 {cname}")
                continue
            if len(actual) != 4:
                print(f"  ✗ {cname} 长度不是 4: {actual!r}")
                problems.append(f"{cname} 非法")
                continue
            diff = max(abs(a - b) for a, b in zip(actual, expect))
            ok = diff <= CROP_TOL
            mark = "✓" if ok else "✗"
            print(f"  {mark} {cname}: 偏差 {diff:.4f}（容差 {CROP_TOL}）")
            if not ok:
                problems.append(f"{cname} 偏离期望 {diff:.4f}")

    # ④ 模板文件存在
    print("\n[4] 模板文件")
    tpls = {
        "f.png": PROJECT / "assets/m7a/images/screen/divergent_universe/f.png",
        "door.png": PROJECT / "assets/m7a/images/screen/divergent_universe/door.png",
        "stage.png": PROJECT / "assets/m7a/images/screen/divergent_universe/stage.png",
        "enemy.png": PROJECT / "assets/m7a/images/screen/divergent_universe/enemy.png",
        "divergent.onnx": PROJECT / "assets/m7a/model/divergent.onnx",
    }
    for label, path in tpls.items():
        if path.is_file():
            print(f"  ✓ {label}  ({path.stat().st_size} B)")
        else:
            print(f"  ✗ {label} 不存在: {path}")
            problems.append(f"模板缺失 {label}")

    # ⑤ 语法编译（整个包，防写完就坏）
    print("\n[5] 全包语法编译")
    bad = []
    for py in sorted((SRC / "sr_od/app/div_uni").rglob("*.py")):
        try:
            compile(py.read_text(encoding="utf-8"), str(py), "exec")
        except SyntaxError as exc:
            bad.append((py, exc))
    if bad:
        for py, exc in bad:
            print(f"  ✗ {py.relative_to(SRC)}:{exc.lineno} {exc.msg}")
        problems.append(f"语法错误 {len(bad)} 个")
    else:
        print("  ✓ 全部通过")

    # 汇总
    print("\n" + "=" * 68)
    if problems:
        print(f"  结果：✗ {len(problems)} 个问题")
        for p in problems:
            print(f"    - {p}")
    else:
        print("  结果：✓ 全部通过")
    print("=" * 68)
    return 0 if (not problems or not args.strict) else 1


if __name__ == "__main__":
    raise SystemExit(main())
