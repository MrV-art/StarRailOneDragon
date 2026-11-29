# -*- coding: utf-8 -*-
"""敌人检测回归（真帧）：positive 必须 True、negative 必须 False。

由来 2026-11-29 12:5x（作者看 r68 录像发现「从怪旁边插肩而过」，日志却说 `名牌=False`）：
  · 17x25 的 `enemy_4k.png` 模板在本场景没有区分度（真怪帧 0.998 / 其余 0.6~0.7）
  · `get_single_line_text(crop=顶部)` 只返回一行（实测 '(9/13）'）⇒ 名牌永远读不到
  · 真实实现必须是：**裁顶部 25% → perform_ocr → 扫描全部文字找「等级N」**
本测试用真帧锁死这个语义，任何"提速优化"破坏它就红。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import cv2  # noqa: E402
from sr_od.app.div_uni.m7a_compat import auto  # noqa: E402
import numpy as np  # noqa: E402

FX = ROOT / "tools" / "dbg" / "fixtures" / "vision" / "enemy"
PAT = re.compile(r"等级\s*\d+|Lv\.?\s*\d+")


def detect(img_bgr) -> bool:
    """离线复刻 `_see_enemy_ocr`：注入截图 → 裁顶部 25% → OCR → 扫「等级N」。"""
    from sr_od.app.div_uni.m7a_compat import auto

    h = img_bgr.shape[0]
    top = img_bgr[: int(h * 0.25), :]
    auto._set_screenshot_for_test(cv2.cvtColor(top, cv2.COLOR_BGR2RGB))
    try:
        auto.perform_ocr()
        for _b, (txt, _sc) in (auto.ocr_result or []):
            if PAT.search(txt or ""):
                return True
        return False
    finally:
        auto.clear_injected_screenshot()


def main() -> int:
    ok = True
    pos = sorted((FX / "positive").glob("*.jpg"))
    neg = sorted((FX / "negative").glob("*.jpg"))
    print(f"  fixture: positive {len(pos)} / negative {len(neg)}")
    if not pos or not neg:
        print("  X fixture 缺失")
        return 1
    # ① 先测**实时模板路径**（≈5-10ms，真机每 0.1~0.2 秒都跑这个）
    #    DU_RUNNER_PATH 可指向"被故意改坏"的 runner 副本（闸门自测/变异测试用）
    import os

    override = os.environ.get("DU_RUNNER_PATH")
    if override:
        import importlib.util

        spec = importlib.util.spec_from_file_location("runner_override", override)
        R = importlib.util.module_from_spec(spec)
        sys.modules["runner_override"] = R
        spec.loader.exec_module(R)
    else:
        from sr_od.app.div_uni.m7a_port import runner as R

    for f in pos + neg:
        want = f.parent.name == "positive"
        img = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        auto._set_screenshot_for_test(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        try:
            got = R._see_enemy_fast()
        finally:
            auto.clear_injected_screenshot()
        ok &= (got == want)
        print(f"  [fast {'OK' if got == want else 'FAIL'}] {f.parent.name}/{f.name} -> {got}（期望 {want}）")
    # ② 再测 OCR 路径（模板没命中时的兜底）
    for f in pos:
        img = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        got = detect(img)
        ok &= got
        print(f"  [{'OK' if got else 'FAIL'}] positive {f.name} -> {got}（期望 True）")
    for f in neg:
        img = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        got = detect(img)
        ok &= (not got)
        print(f"  [{'OK' if not got else 'FAIL'}] negative {f.name} -> {got}（期望 False）")
    print(f"  结果：{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
