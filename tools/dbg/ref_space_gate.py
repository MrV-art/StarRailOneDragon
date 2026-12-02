# -*- coding: utf-8 -*-
"""静态闸门 #26：**1920 空间的坐标字面量不许乱用**（作者要求"整个工程审批"）。

由来（2026-12-02，一次连续跑损失一趟）：
    `TargetTracker` 的 `center_px=960 / v0=3460` 与 `runner` 里
    `err = cx_p - 960` / `dead = int(0.015 * 1920)` / `auto.mouse_move(960, 540)`
    全是 **1920 空间**的写法，而我们的帧与坐标统一在 **4K 参考空间**
    （REF_W=3840 / REF_CX=1920 / REF_DEAD_RATIO=0.015）。
    后果：err 恒偏 +960、预测位移只有真实一半 ⇒ **丢框后在同一方向反复大转**。

为什么之前 22 道闸门都没抓到：没有任何一道闸门看"数值属于哪个坐标系"。
运行时断言 `_ref_assert_cx()` 只加在少数调用点，漏掉的路径照样跑。

判据（只扫**我们自己的模块**；M7A 移植层天然是 1920 空间，整体豁免）：
  R1 `- 960` / `+ 960` / `= 960` / `960.0`（把 960 当中心）
  R2 `mouse_move(960` / `mouse_click(960`（把 1920 空间的点当屏幕坐标）
  R3 `* 1080` / `* 1920`（把 1080/1920 当像素上限）
白名单：`tools/dbg/ref_space_allowlist.json`，每条必须写**理由**。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"
ALLOW = Path(__file__).resolve().parent / "ref_space_allowlist.json"

#: 整体豁免的模块（M7A 原样移植 / 换算层 / 第三方）
EXEMPT_FILES = {
    "divergent_universe.py",   # M7A 原样移植：crop 全用 /1920 /1080 比例，天然自适应
    "scaled_params.py",        # 换算表本身
}

RULES = (
    ("R1 当中心用的 960", re.compile(r"(?:[-+=]\s*960(?:\.0)?\b)")),
    ("R2 鼠标点用 1920 空间", re.compile(r"mouse_(?:move|click)\(\s*960")),
    ("R3 乘 1080/1920 当像素", re.compile(r"\*\s*(?:1080|1920)\b")),
)


def load_allow() -> list[dict]:
    if not ALLOW.is_file():
        return []
    try:
        return json.loads(ALLOW.read_text(encoding="utf-8")).get("allow", [])
    except Exception:                       # noqa: BLE001
        return []


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    allow = load_allow()
    bad: list[str] = []
    scanned = 0
    for p in sorted(SRC.glob("*.py")):
        if p.name in EXEMPT_FILES or p.name.startswith("_"):
            continue
        scanned += 1
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            code = line.split("#", 1)[0]
            if not code.strip():
                continue
            for rule_name, pat in RULES:
                if not pat.search(code):
                    continue
                hit = (p.name, line.strip(), rule_name)
                if any(a.get("file") == p.name and a.get("line") == line.strip()
                       and a.get("reason") for a in allow):
                    continue
                bad.append(f"{p.name}:{i}  [{rule_name}]  {line.strip()[:96]}")
                break

    print(f"  扫描 {scanned} 个模块（豁免：{', '.join(sorted(EXEMPT_FILES))}）")
    if allow:
        print(f"  白名单 {len(allow)} 条（每条都有理由）")
    if bad:
        print(f"  X {len(bad)} 处 1920 空间字面量不在白名单：")
        for b in bad:
            print(f"    · {b}")
        print("  结果：FAIL —— 4K 参考空间的代码里不许出现 1920 空间字面量（改用 REF_CX / REF_W）")
        print("        确属合法（例如 auto.* 的 1920 归一化 OCR）时，加进 ref_space_allowlist.json 并写理由")
        return 1
    print("  ✓ 没有未登记的 1920 空间字面量")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
