#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""m7a_oracle —— 拿一张标准帧(1920x1080)，用**三月七助手自己的代码**判断一遍。

用途（2026-11-24 作者要求）：
    移植版卡住时，不要把"M7A 会怎么做"靠猜 —— 直接把当前画面喂给 M7A 的识别函数，
    看它给什么答案（模板分数、OCR 文本、门/敌人检测、界面分类）。

原理：
    机器上还有一个**源码安装**（`D:\\_GAME_miHoYo_StarRail_March7thAssistant`，
    frozen=false），可以用它自带的 `.venv` 直接 import 它的模块；再把
    `Screenshot.take_screenshot` 替换成"返回我们传入的这张图"，就能离线问诊。

用法（**必须**用它自己 venv 的 python，因为要 import 它的依赖）：
    D:\\_GAME_miHoYo_StarRail_March7thAssistant\\.venv\\Scripts\\python.exe ^
        tools\\m7a_oracle.py --frame debug\\n15_now.png

    # 也可以用参数指定另一份 assets（比如用 v2026.11.20 冻结版的图，跟我们移植一致）
    ... --assets "D:\\_GAME_miHoYo_Star Rail_March7thAssistant"

注意：
    * GPL-3：这里只"调用"M7A 的代码，没有复制它的实现；M7A 与本工程都按 GPL-3 使用。
    * 只读：本工具不按键、不点击、不改配置。
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback

#: 与移植版保持一致的裁剪（M7A 的 crop 语义是 (x, y, 宽, 高) 比例）
STAGE_CROP = (33 / 1920, 52 / 1080, 68 / 1920, 60 / 1080)
STAGE_LINE_CROP = (57 / 1920, 15 / 1080, 260 / 1920, 27 / 1080)
ENEMY_CROP = (675 / 1920, 41 / 1080, 274 / 1920, 37 / 1080)
F_CROP = (998 / 1920, 473 / 1080, 40 / 1920, 30 / 1080)

TEMPLATES = {
    "stage.png": STAGE_CROP,
    "enemy.png": ENEMY_CROP,
    "door.png": (60 / 1920, 40 / 1080, 300 / 1920, 60 / 1080),
}


def _load_frame(path: str):
    import cv2
    from PIL import Image

    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f"读不到图片：{path}")
    if img.shape[1] != 1920 or img.shape[0] != 1080:
        print(f"⚠ 图片不是 1920x1080（实际 {img.shape[1]}x{img.shape[0]}），"
              f"比例裁剪会偏，建议先缩放到标准帧")
    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))


def _patch_screenshot(pil):
    """让 M7A 的截图函数直接返回我们这张图（crop 交给它自己算）。"""
    from module.automation.screenshot import Screenshot

    def fake_take_screenshot(title=None, crop=(0, 0, 1, 1), **_kw):
        w, h = pil.size
        l = int(w * crop[0])
        t = int(h * crop[1])
        r = int(w * (crop[0] + crop[2]))
        b = int(h * (crop[1] + crop[3]))
        return pil.crop((l, t, r, b)), (l, t, w, h), 1.0

    Screenshot.take_screenshot = staticmethod(fake_take_screenshot)
    Screenshot.get_window = staticmethod(lambda title: False)  # 不走真实窗口分支


def main() -> int:
    ap = argparse.ArgumentParser(description="用 M7A 自己的代码判断一张标准帧")
    ap.add_argument("--frame", required=True, help="标准帧 PNG（1920x1080）")
    ap.add_argument("--code", default=r"D:\_GAME_miHoYo_StarRail_March7thAssistant",
                    help="M7A 源码安装目录（含 module/ tasks/）")
    ap.add_argument("--assets", default=r"D:\_GAME_miHoYo_Star Rail_March7thAssistant",
                    help="assets 所在目录（相对路径 ./assets/... 从它解析）")
    args = ap.parse_args()

    frame_path = os.path.abspath(args.frame)
    pil = _load_frame(frame_path)

    # 资源相对路径 => 在 assets 目录里跑；代码从源码目录 import
    os.chdir(args.assets)
    sys.path.insert(0, args.code)

    print("=" * 78)
    print(f"画面：{frame_path}")
    print(f"代码：{args.code}")
    print(f"资源：{args.assets}")
    print("=" * 78)

    try:
        _patch_screenshot(pil)
        from module.automation import auto  # noqa: E402  单例，import 即初始化
    except Exception:
        print("✗ 初始化 M7A auto 失败：")
        traceback.print_exc()
        return 2

    def show(title: str, fn):
        print(f"\n--- {title} ---")
        try:
            print(f"   → {fn()!r}")
        except Exception as exc:                       # noqa: BLE001
            print(f"   ✗ {type(exc).__name__}: {exc}")

    # ① 模板类
    for name, crop in TEMPLATES.items():
        target = f"./assets/images/screen/divergent_universe/{name}"
        if not os.path.isfile(target.lstrip("./")):
            print(f"\n--- 模板 {name} ---\n   （资源不存在，跳过）")
            continue
        show(
            f"模板 {name}（threshold 0.9）",
            lambda t=target, c=crop: auto.find_element(t, "image", 0.9, crop=c),
        )

    # ② OCR 类
    show("OCR 阶段行 (57,15,260,27)/1920",
         lambda: auto.get_single_line_text(crop=STAGE_LINE_CROP))
    show("OCR 整屏（前 12 条）", lambda: [
        t for _, (t, _s) in (auto.take_screenshot() and auto.perform_ocr() or auto.ocr_result or [])
    ][:12])

    # ③ F 交互提示
    show("F 交互提示",
         lambda: auto.find_element("./assets/images/share/base/F.png", "image", 0.9, crop=F_CROP))

    # ④ 界面分类（M7A 的 screen 状态机）
    def _screen():
        from module.screen import screen
        return screen.get_current_screen(autotry=False)

    show("screen.get_current_screen()", _screen)

    # ⑤ 差分宇宙模块自己的检测（门 / 事件）
    def _du():
        from tasks.weekly.divergent_universe import DivergentUniverse

        du = DivergentUniverse()
        return {"door": du.detect_random_door(), "events": du.detect_events()}

    show("DivergentUniverse.detect_random_door() / detect_events()", _du)

    print("\n" + "=" * 78)
    print("问诊完成。对照移植版的判断，差异处就是下一步要修的地方。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
