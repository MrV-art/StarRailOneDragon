# -*- coding: utf-8 -*-
"""热循环吞吐测试（动态）：证明"实时判据"确实是毫秒级。

由来 2026-11-29 13:1x：`_see_enemy(fast_only=True)` 在走位循环里实际每次
180~1800ms（掉进 OCR 兜底），导致 3 秒窗口只查 1~2 次、17 秒没有任何 decision。
静态检查（latency_lint.py）能拦"已知贵函数"，但拦不住"函数被改慢了"，所以再加这条动态断言。

判据（单次耗时，超了就红）：
    _see_enemy_fast()       <= 25 ms   （实机 8~15ms）
    _screen_sig()           <= 10 ms
    _band_bright_ratio()    <= 120 ms  （含一次截图）
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

FX = ROOT / "tools" / "dbg" / "fixtures" / "vision" / "enemy" / "positive"

LIMITS = {
    "_see_enemy_fast": 25.0,
    "_screen_sig": 10.0,
    "_band_bright_ratio": 120.0,
}


def main() -> int:
    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner as R

    frames = sorted(FX.glob("*.jpg"))
    if not frames:
        print("  X 缺少 fixture（positive 帧）")
        return 1
    img = cv2.imdecode(np.frombuffer(frames[0].read_bytes(), np.uint8), cv2.IMREAD_COLOR)

    ok = True
    for name, limit in LIMITS.items():
        fn = getattr(R, name, None)
        if fn is None:
            print(f"  [SKIP] {name} 不存在")
            continue
        times = []
        auto._set_screenshot_for_test(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        try:
            fn()  # 预热（首次含模板读盘 / OCR 会话）
            for _ in range(5):
                t0 = time.perf_counter()
                fn()
                times.append((time.perf_counter() - t0) * 1000)
        finally:
            try:
                auto.clear_injected_screenshot()
            except Exception:  # noqa: BLE001
                pass
        avg = sum(times) / len(times)
        good = avg <= limit
        ok &= good
        print(f"  [{'OK' if good else 'FAIL'}] {name:22} 平均 {avg:6.1f} ms（上限 {limit:.0f}）")

    print(f"  结果：{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
