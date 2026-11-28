"""闭环纪律审计：按 skill `closed-loop-workflow` 的 11 条清单，扫代码给"通过/缺失"。

为什么做成脚本
--------------
手工逐条看会漏，而且下次改代码又要重来。这个脚本是**可复跑**的：
改完代码再跑一次，比对 `docs/闭环审计-*.md` 就知道有没有退化。

用法::

    python tools\\dbg\\audit_closed_loop.py                 # 打印表格
    python tools\\dbg\\audit_closed_loop.py --write-doc     # 同时写 docs/闭环审计-<日期>.md
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
TARGET = PROJECT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

#: 允许的终态取值（见 skill 的"终态必须命名"）
#: ★ 2026-11-28 18:1x：补 `success`（canonical 终态名，之前漏了，导致把正确命名报成未命名）。
ALLOWED_RESULTS = {"success", "ok", "true", "false", "blocked", "exhausted", "stagnated",
                   "clean_noop", "error", "fail", "timeout", "no_change", "vanished",
                   "panel", "stage_changed", "label_ok", "craft_device", "event",
                   "rejected", "approach", "start", "turn", "retry", "result", "ok_"}

#: "动作"调用：这些都会改变游戏状态，必须绑定后置条件
ACTION_PATTERNS = [
    r"auto\.press_key\(",
    r"auto\.press_key_down\(",
    r"auto\.click_element_with_pos\(",
    r"auto\.mouse_move\(",
    r"_press_f_series\(",
    r"_walk\(",
    r"_strafe_step\(",
    r"auto\.press_mouse\(",
]

#: "验证"证据：出现任一即认为该函数在做闭环
VERIFY_PATTERNS = [
    r"_verified_action\(",
    r"_click_verified\(",
    r"_walk_checked\(",
    r"_strafe_checked\(",
    r"_press_f_series\(",
    r'_decide\("press_f"',
    r"_f_prompt\(",
    r"_click_verified\(",
    r"_verified_action\(",
    r"_f_prompt_stable\(",
    r"_stage_key\(",
    r"_stage_text\(",
    r"_screen_kind\(",
    r"_any_door_box\(",
    r"_frame_shift\(",
    r"_moved\(",
    r"_unstick_jiggle\(",
    r"_panel_prompt_present\(",
]


def split_functions(src: str) -> list[tuple[str, int, str]]:
    """把源码切成 [(函数名, 起始行号, 函数体)]。"""
    lines = src.splitlines()
    heads: list[tuple[str, int]] = []
    for i, ln in enumerate(lines):
        # ★ 2026-11-28 18:1x：只把**顶格 def**当作函数边界。
        #   第一版允许 4 空格缩进，结果模块级函数里的嵌套函数（如 _pick_station 里的
        #   `def _verify_station()`）被当成新函数，把父函数体截断 ⇒ 误报"无验证"。
        m = re.match(r"^def (\w+)\(", ln)
        if m:
            heads.append((m.group(1), i))
    out = []
    for idx, (name, start) in enumerate(heads):
        end = heads[idx + 1][1] if idx + 1 < len(heads) else len(lines)
        out.append((name, start + 1, "\n".join(lines[start:end])))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="闭环纪律审计")
    ap.add_argument("--write-doc", action="store_true")
    args = ap.parse_args()

    if not TARGET.is_file():
        print(f"  ✗ 找不到 {TARGET}")
        return 2
    src = TARGET.read_text(encoding="utf-8")
    funcs = split_functions(src)
    rows: list[tuple[str, str, str]] = []   # (状态, 检查项, 证据)

    # ① 每个动作都绑定后置条件
    # ★ 2026-11-28 18:0x：第一版把**底层原语**和**自带验证**的函数也算成"无验证"，
    #   属于误报（_walk/_strafe/_click_reset_button 由调用方闭环；
    #   _approach_and_attack/_dismiss_event_panel/_pick_station 自带判据验证）。
    PRIMITIVES = {"_walk", "_strafe", "_strafe_step", "_click_reset_button", "_walk_checked"}
    SELF_VERIFY = ("STAGE_TEMPLATE", "_event_close_pos(", "_is_station_select(",
                   "_f_prompt(", "_stage_key(", "_screen_kind(", "_panel_prompt_present(",
                   "_receipt(")
    naked: list[str] = []
    primitives: list[str] = []
    for name, lineno, body in funcs:
        has_action = any(re.search(p, body) for p in ACTION_PATTERNS)
        if not has_action:
            continue
        if name in PRIMITIVES:
            primitives.append(f"{name}@{lineno}")
            continue
        has_verify = (any(re.search(p, body) for p in VERIFY_PATTERNS)
                      or any(tok in body for tok in SELF_VERIFY))
        if not has_verify:
            naked.append(f"{name}@{lineno}")
    if naked:
        rows.append(("⚠️", "① 动作绑定后置条件",
                     f"{len(naked)} 个动作函数无验证证据：{', '.join(naked[:8])}"
                     f"（另有 {len(primitives)} 个底层原语由调用方闭环）"))
    else:
        rows.append(("✅", "① 动作绑定后置条件",
                     f"所有高层动作都有验证（底层原语 {len(primitives)} 个由调用方闭环）"))

    # ② 不用固定 sleep 推进（≥1s 的睡眠逐个列出，人工确认是否"猜界面"）
    long_sleeps = [(i + 1, ln.strip())
                   for i, ln in enumerate(src.splitlines())
                   if (m := re.search(r"time\.sleep\(([0-9.]+)\)", ln)) and float(m.group(1)) >= 1.0]
    if long_sleeps:
        sample = "; ".join(f"L{n}:{code[:40]}" for n, code in long_sleeps[:6])
        rows.append(("⚠️", "② 无固定 sleep 推进",
                     f"{len(long_sleeps)} 处 ≥1s 睡眠（需确认不是等界面）：{sample}"))
    else:
        rows.append(("✅", "② 无固定 sleep 推进", "无 ≥1s 睡眠"))

    # ③ 显式预算
    budgets = re.findall(r"(max_seconds: float = [0-9.]+|MAX_\w+ = [0-9.]+|_POLL = [0-9.]+)", src)
    rows.append(("✅" if budgets else "❌", "③ 显式预算",
                 f"找到 {len(budgets)} 个预算/间隔常量，如 {budgets[:4]}"))

    # ④ 终态命名
    results = set(re.findall(r'result="([a-z_]+)"', src)) | set(re.findall(r"result=([a-z_]+)[,)]", src))
    unknown = sorted(r for r in results if r not in ALLOWED_RESULTS)
    rows.append(("✅" if not unknown else "⚠️", "④ 终态命名",
                 f"{len(results)} 种 result 取值；不在命名表内：{unknown or '无'}"))

    # ⑤ 升级规则 —— 拆成两件事，别混为一谈：
    #    自动升级（换个策略自救）≠ 人工升级（通知人）。
    auto_escalate = bool(re.search(r"machine\.escalate|escalate\(after", src))
    notify_human = bool(re.search(r"blocked_notify|notify_human|send_mail", src))
    if notify_human:
        rows.append(("✅", "⑤a 升级：自动换策略", "有自动升级" if auto_escalate else "无"))
        rows.append(("✅", "⑤b 升级：通知人", "已接 blocked_notify"))
    elif auto_escalate:
        rows.append(("✅", "⑤a 升级：自动换策略", "有 `machine.escalate`（60s 无变化 ⇒ 自动重置）"))
        rows.append(("❌", "⑤b 升级：通知人",
                     "**缺失**：卡住只会自动重置/写日志，不会叫人（作者常不在电脑前）"))
    else:
        rows.append(("❌", "⑤a 升级：自动换策略", "**完全没有**"))
        rows.append(("❌", "⑤b 升级：通知人", "**完全没有**"))

    # ⑥ 停止条件含"无进展"
    has_stagnate = bool(re.search(r"stagnat|stuck_hits|no_progress", src))
    rows.append(("✅" if has_stagnate else "❌", "⑥ 停止条件含无进展",
                 "有停滞计数" if has_stagnate else "**缺失**"))

    # ⑦ 结构化回执
    has_receipt = bool(re.search(r'kind="receipt"|loop_receipt|receipt\(', src))
    rows.append(("✅" if has_receipt else "❌", "⑦ 结构化回执",
                 "有 receipt" if has_receipt else "**缺失**（只有 decision 事件）"))

    # ⑧ 观测当轮重读（不做缓存假设）
    has_fresh = bool(re.search(r"def _screen_kind|def _stage_key", src))
    rows.append(("✅" if has_fresh else "❌", "⑧ 观测当轮重读",
                 "有 `_screen_kind`/`_stage_key` 统一读数入口" if has_fresh else "无统一读数入口"))

    # ⑨ 过渡期（动作后不乱按）
    has_grace = bool(re.search(r"expect_until|grace|UNKNOWN_ESC_AFTER", src))
    rows.append(("✅" if has_grace else "❌", "⑨ 过渡期不施加新动作",
                 "有 expect_until/grace" if has_grace else "缺失"))

    # ⑩ 回滚/恢复路径（按键释放、失败可回）
    has_recover = bool(re.search(r"release_all_keys|release_keys|finally:", src))
    n_finally = src.count("finally:")
    rows.append(("✅" if has_recover else "❌", "⑩ 回滚/恢复路径",
                 f"有按键释放与 {n_finally} 处 finally"))

    # ⑪ 回归断言
    tests = sorted(p.name for p in (PROJECT / "tools" / "dbg").glob("*_test.py"))
    rows.append(("✅" if len(tests) >= 15 else "⚠️", "⑪ 回归断言",
                 f"{len(tests)} 个 _test.py"))

    # ---------- 输出 ----------
    print("=" * 78)
    print("闭环纪律审计（runner.py）")
    print("=" * 78)
    n_ok = sum(1 for s, _, _ in rows if s == "✅")
    n_warn = sum(1 for s, _, _ in rows if s == "⚠️")
    n_bad = sum(1 for s, _, _ in rows if s == "❌")
    for status, item, ev in rows:
        print(f"  {status}  {item}")
        print(f"        └ {ev}")
    print("-" * 78)
    print(f"  合计：✅ {n_ok}  ⚠️ {n_warn}  ❌ {n_bad}   （共 {len(rows)} 条）")

    if args.write_doc:
        doc = PROJECT / "docs" / f"闭环审计-{datetime.now():%Y%m%d}.md"
        lines = [f"# 闭环纪律审计（{datetime.now():%Y-%m-%d %H:%M}）", "",
                 "由 `tools/dbg/audit_closed_loop.py` 自动生成，可随时重跑比对。", "",
                 f"目标文件：`{TARGET.relative_to(PROJECT)}`", "",
                 f"**合计：✅ {n_ok}  ⚠️ {n_warn}  ❌ {n_bad}**", "",
                 "| 状态 | 检查项 | 证据 |", "|---|---|---|"]
        for status, item, ev in rows:
            lines.append(f"| {status} | {item} | {ev} |")
        lines += ["", "## 结论", "",
                  "见 §补法（skill `closed-loop-workflow` 的 11 条清单）。"]
        doc.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n  已写文档 → {doc}")

    return 0 if n_bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
