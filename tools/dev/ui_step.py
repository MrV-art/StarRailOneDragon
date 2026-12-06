# -*- coding: utf-8 -*-
"""按命令行脚本操作游戏界面（**复用 div_uni_auto 现成 helper**，不另写实现）。

用法（作者指挥逐步走路径时用，每步都会打印当前屏 OCR）::

    python tools/dev/ui_step.py esc
    python tools/dev/ui_step.py "click:指南"
    python tools/dev/ui_step.py snap                     # 只截图 + 打印 OCR（不发按键）

动作：
    esc              按一次 ESC
    click:<文字>      OCR 找该文字并点击（复用 div_uni_auto.ocr_find / click_phys）
    wait:<秒>         等待
    snap             截图 + 打印 OCR（文字 + 中心坐标），存到 debug_shots/ui_steps/
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
OUT = Path(r"D:\_GAME_miHoYoAutomation\debug_shots\ui_steps")


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    OUT.mkdir(parents=True, exist_ok=True)
    from sr_od.app.div_uni import div_uni_auto as A

    # 复用现成实现：div_uni_auto.press（pyautogui 按键）/ find_game + ensure_foreground
    _h = A.find_game()
    if _h:
        A.ensure_foreground(_h)
        print(f"  · 前台已确认为游戏窗口（h={hex(_h)}）")
    else:
        print("  · ⚠ 没找到游戏窗口，先继续（按键可能无效）")

    def snap(tag: str) -> None:
        img = A.screenshot()
        items = A.ocr_items(img)
        ts = time.strftime("%H%M%S")
        path = OUT / f"{ts}_{tag}.png"
        try:
            import cv2
            cv2.imwrite(str(path), img)
        except Exception:
            path = None
        print(f"  [snap] {ts} 帧={path}")
        print(f"  [snap] area={A.area_kind(items)}  文字数={len(items)}")
        for t, s, cx, cy in items:
            if s >= 0.6:
                print(f"         ({cx:6.0f},{cy:6.0f}) {s:.2f}  {t}")

    if not argv:
        print(__doc__)
        return 0

    for act in argv:
        print(f"== {act} ==")
        if act == "snap":
            snap("snap")
        elif act == "esc":
            A.press("escape", 0.8)
            snap("esc")
        elif act.startswith("click:"):
            text = act.split(":", 1)[1]
            p = A.ocr_find(text)
            if not p:
                print(f"  ✗ 没找到「{text}」")
                snap("miss")
                return 2
            print(f"  · 点「{text}」@ ({p[0]},{p[1]})")
            A.click_phys(p[0], p[1], settle=1.0)
            time.sleep(0.8)
            snap("click_" + text.replace("/", "_"))
        elif act.startswith("clickat:"):
            _x, _y = act.split(":", 1)[1].split(",")
            import sr_od.app.div_uni.div_uni_auto as _du
            _du.click_phys(int(_x), int(_y), settle=1.2)
            print(f"  · 点坐标 ({_x},{_y})")
            snap("clickat")
        elif act.startswith("wait:"):
            time.sleep(float(act.split(":", 1)[1]))
            snap("wait")
        else:
            print(f"  ✗ 不认识的动作：{act}")
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
