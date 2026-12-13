# -*- coding: utf-8 -*-
"""闸门 ㉖「禁止裸 OCR 点击」—— 作者 2026-12-13 要求。

作者原话：「我觉得应该加个闸门，不允许单纯的 OCR，我的想法是加上区域大致范围、
可分辨的标志、相对位置等等之类的。」

## 什么算「裸 OCR 点击」

拿 OCR 读到的文字坐标**直接点**，没有区域限定、没有可分辨标志、没有唯一性校验：

    click_text('确定')      click_txt('取消')      ocr_find('开始游戏') → click
    _find_text_pos('确定')  → click

## 为什么危险（本项目实机证据）

* 2026-12-13 18:1x 事件「猜拳游戏」：正文里也有「**如果你选择现在掀桌…**」，
  裸 OCR 会把它当按钮；
* 同日 16:2x：「模式选择」页与大世界都有「继续进度」「状态效果」⇒ 裸关键词误判；
* 2026-12-11：「选卡页」点裸文字点到了卡面描述（y=0.52）而不是图案区。

## 正确做法（新代码必须用）

`ui_locate.locate_event_action()` 那种多判据：**区域 ROI + 形状/边框 + 图标或文字 + 唯一性**，
任一不符就拒点（并返回拒因）。

## 本闸门的机制：**棘轮（ratchet）**

存量太多（旧代码里几十处），一次性重写不现实。所以：

1. `tools/dev/bare_ocr_baseline.json` 记录**当前每个文件的计数**；
2. 闸门要求 **计数不许增加**（等于允许，超过就红）；
3. 确实需要在旧风格里加一处的，必须 `--update` 抬基线，并把这个 diff 一起提交
   （评审时一眼可见 = 强制"先审后写"）。

用法：
    python tools/dbg/bare_ocr_gate.py            # 检查（闸门用）
    python tools/dbg/bare_ocr_gate.py --update    # 抬基线（要有理由）
    python tools/dbg/bare_ocr_gate.py --selftest  # 自测
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASELINE = os.path.join(REPO, "tools", "dev", "bare_ocr_baseline.json")

#: 裸 OCR 点击的入口（拿文字直接点）
PATTERNS = (
    "click_text(",
    "click_txt(",
    "ocr_find(",
    "_find_text_pos(",
)

#: 不扫描的目录（测试/调试工具允许自己做实验，但实现里不许）
SKIP_DIRS = ("tests/", "tools/dbg/", "tools/dev/", ".venv", "build/", "dist/")


def _iter_sources():
    for pat in ("src/**/*.py", "tools/**/*.py"):
        for f in glob.glob(os.path.join(REPO, pat), recursive=True):
            rel = os.path.relpath(f, REPO).replace("\\", "/")
            if any(s in rel for s in SKIP_DIRS):
                continue
            yield rel, f


def _count_file(path: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    try:
        text = io.open(path, encoding="utf-8", errors="replace").read()
    except Exception:  # noqa: BLE001
        return counts
    for p in PATTERNS:
        n = text.count(p)
        if n:
            counts[p] = n
    return counts


def collect() -> dict[str, dict[str, int]]:
    out = {}
    for rel, full in _iter_sources():
        c = _count_file(full)
        if c:
            out[rel] = c
    return out


def load_baseline() -> dict[str, dict[str, int]]:
    if not os.path.isfile(BASELINE):
        return {}
    try:
        return json.loads(io.open(BASELINE, encoding="utf-8").read() or "{}")
    except Exception:  # noqa: BLE001
        return {}


def check(verbose: bool = True) -> tuple[bool, list[str]]:
    cur = collect()
    base = load_baseline()
    bad: list[str] = []
    for rel, counts in sorted(cur.items()):
        b = base.get(rel, {})
        for p, n in counts.items():
            allowed = int(b.get(p, 0))
            if n > allowed:
                bad.append(f"{rel}: 新增裸 OCR 点击 {p}（{allowed} → {n}）—— "
                           f"请改用 ui_locate 多判据；确需放宽就 `--update` 抬基线并说明理由")
    for rel, b in sorted(base.items()):
        if rel not in cur and verbose:
            print(f"  提示：{rel} 已无裸 OCR（可考虑从基线移除）")
    if verbose:
        total = sum(sum(c.values()) for c in cur.values())
        print(f"  扫描 {len(cur)} 个文件，裸 OCR 点击共 {total} 处（基线 {sum(sum(c.values()) for c in base.values())} 处）")
    return (not bad), bad


def main() -> int:
    ap = argparse.ArgumentParser(description="闸门 ㉖：禁止新增裸 OCR 点击")
    ap.add_argument("--update", action="store_true", help="把当前计数写成新基线（棘轮只许手动抬）")
    ap.add_argument("--selftest", action="store_true", help="自测：临时文件里新增一处必须被抓到")
    args = ap.parse_args()

    if args.selftest:
        tmpdir = os.path.join(REPO, "tools", "dev", "_bare_ocr_selftest.py")
        io.open(tmpdir, "w", encoding="utf-8").write("def f():\n    click_text('确定')\n")
        # 自测直接比对计数，不写基线（避免污染）
        c = _count_file(tmpdir)
        os.remove(tmpdir)
        ok = c.get("click_text(", 0) == 1
        print("  ✅ 自测：新增裸 OCR 能被计入" if ok else "  ❌ 自测失败：没计入")
        return 0 if ok else 1

    if args.update:
        cur = collect()
        os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
        io.open(BASELINE, "w", encoding="utf-8", newline="\n").write(
            json.dumps(cur, ensure_ascii=False, indent=2, sort_keys=True))
        print(f"已写入基线：{BASELINE}（{len(cur)} 个文件）")
        return 0

    ok, bad = check()
    if not ok:
        print("❌ 禁止裸 OCR 点击（㉖）未通过：")
        for b in bad:
            print("   " + b)
        return 1
    print("✅ 禁止裸 OCR 点击（㉖）：没有新增")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
