# -*- coding: utf-8 -*-
"""影子对照分析：把 `[影子对照] 旧state=... 新决策=...` 的行汇总成对照表。

用法：
    python tools/dbg/shadow_compare.py .log\\continuous_20261213.log
    python tools/dbg/shadow_compare.py <log> --full     # 打印每条对照

输出：
    · 每类「旧state → 新决策」的出现次数（按次数降序）
    · 一致/不一致的粗判（旧 state 与新决策里的关键词是否指向同一个动作）
    · 不一致的样本上下文，便于人工判断谁对
"""
from __future__ import annotations

import argparse
import io
import re
import sys
from collections import Counter

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

PAT = re.compile(r"\[影子对照\] 旧state='([^']*)' 新决策='(.*)'\s*$")

#: 旧 state → 新决策里应出现的关键词（用来粗判"是否等价"）
EXPECT = {
    "pick_station": ("station", "选卡", "站点"),
    "bless_choose": ("choice", "选", "祝福"),
    "pick_equation": ("choice", "选", "方程"),
    "pick_mask": ("mask", "面具", "选"),
    "pick_miracle": ("choice", "奇", "选"),
    "pause_panel": ("pause", "暂离", "重置"),
    "phone_menu": ("menu", "ESC", "esc"),
    "popup_blank": ("popup", "空白", "关闭"),
    "in_area": ("门", "开怪", "走", "事件", "重置"),
    "settle": ("settle", "结算", "主界面"),
    "mode_select": ("mode", "模式", "周期演算"),
}


def verdict(old_state: str, new_decision: str) -> str:
    keys = EXPECT.get(old_state)
    if not keys:
        return "?"
    return "一致" if any(k in new_decision for k in keys) else "不同"


def main() -> int:
    ap = argparse.ArgumentParser(description="影子对照分析")
    ap.add_argument("log", help="连续跑日志路径（含 [影子对照] 行）")
    ap.add_argument("--full", action="store_true", help="打印每条对照")
    args = ap.parse_args()

    rows = []
    for line in io.open(args.log, encoding="utf-8", errors="replace"):
        m = PAT.search(line.strip())
        if m:
            rows.append((m.group(1), m.group(2)))
    if not rows:
        print("没找到 [影子对照] 行 —— 跑的时候确认 USE_FLOW_SHADOW=1")
        return 1

    cnt = Counter((s, verdict(s, d)) for s, d in rows)
    print(f"共 {len(rows)} 条影子对照\n")
    print("| 旧 state | 判定 | 次数 |")
    print("|---|---|---|")
    for (s, v), n in cnt.most_common():
        print(f"| `{s}` | {v} | {n} |")

    diffs = [(s, d) for s, d in rows if verdict(s, d) == "不同"]
    print(f"\n不一致 {len(diffs)} 条：")
    for s, d in diffs[:10]:
        print(f"  · 旧={s}｜新={d[:110]}")
    if args.full:
        print("\n--- 全部对照 ---")
        for s, d in rows:
            print(f"  [{verdict(s, d)}] 旧={s}｜新={d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
