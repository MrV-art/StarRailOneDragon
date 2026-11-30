# -*- coding: utf-8 -*-
"""**离线 UI 状态测试**（作者 2026-11-30 要求：先把截图当测试用例跑一遍）

为什么需要：置位/过门这些流程每次都要实机几十秒才能验一次，而它们的判据全是
"看屏幕文字"。把出现过界面截成图存到 `debug/fixtures/ui/`，就能**离线**反复验证：

    · `_screen_kind()` 是否把这些界面判对（pause / du_home / du_confirm / phone_menu / world_entrance / in_run）
    · `_click_reset_button()` 是否点**按钮**而不是正文（精确匹配）

用法：
    python tools/dbg/ui_state_probe.py            # 跑 fixtures 里所有图，打印判定
加新用例：把截图丢进 debug/fixtures/ui/，文件名用 `<期望状态>__<说明>.png`
（例如 `du_confirm__过期进度提示.png`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "ui"
sys.path.insert(0, str(ROOT / "src"))

KNOWN_STATES = ("in_run", "pause", "du_home", "du_confirm", "phone_menu",
                "world_entrance", "terminal", "unknown")


def expected_of(path: Path) -> str:
    head = path.stem.split("__")[0]
    return head if head in KNOWN_STATES else "unknown"


def iter_fixtures():
    if not FIXTURES.is_dir():
        return []
    return sorted(p for p in FIXTURES.glob("*.png"))


def probe(path: Path) -> tuple[str, str, list[str]]:
    """返回 (期望, 实际, 屏幕文字)。只读，不动游戏。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    # ★ Windows + 中文文件名：cv2.imread 读不了非 ASCII 路径，必须走 fromfile/imdecode
    try:
        frame = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        frame = None
    if frame is None:
        return expected_of(path), "READ_ERROR", []
    rows = R._ocr_frame_norm(frame)
    keys = [t for (t, _x, _y) in rows][:12]
    return expected_of(path), R._screen_kind(frame), keys


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    items = iter_fixtures()
    if not items:
        print(f"  ! {FIXTURES} 里没有 png 用例")
        return 1
    bad = 0
    for p in items:
        exp, got, keys = probe(p)
        ok = exp == got or exp == "unknown"     # 文件名不带状态时只打印
        bad += 0 if ok else 1
        print(f"  {'OK ' if ok else 'X  '}{p.name:34} 期望={exp:14} 实际={got:14}")
        print(f"      屏幕文字={keys}")
    print(f"  合计 {len(items)} 个用例，不符 {bad} 个")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
