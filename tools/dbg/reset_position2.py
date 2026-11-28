"""**带验证的重置位置**（ESC → 暂离 → 开始游戏 → 继续进度，每一步都要看到界面变化）。

为什么重写
----------
旧版 `reset_position.py` 只在"读到 `/13` 阶段行"时才点「暂离」。当界面在面板/加载中
（阶段行读不到 → ''）时它会直接跳过暂离，只按一下 ESC —— 于是**根本没重置**，
却在日志里打印"重置成功，用时 5s"。2026-11-28 17:0x 就是这样连续误判的：
角色其实一直停在上一轮跑到的商店角落、面朝绿篱，于是"走不动"被误判成"被挡"。

本脚本的关键区别：**以界面为准，不以阶段行为准**——
1. 先按 ESC 打开暂停面板，**必须看到「暂离」**再点（看不到就再按 ESC，最多 3 次）；
2. 点「暂离」后**必须离开局内**（阶段行消失 或 出现「开始游戏/继续进度」）；
3. 点「开始游戏」→ 点「继续进度」；
4. 最后**必须重新看到阶段行**才算成功，并打印阶段 + 门框 + 存一张图。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))
STAGE_CROP = (0.0, 0.0, 0.30, 0.07)


def main() -> int:
    ap = argparse.ArgumentParser(description="带验证的重置位置")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    def stage() -> str:
        try:
            auto.take_screenshot()
            return (auto.get_single_line_text(crop=STAGE_CROP, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    def click_text(target: str, min_y: float = 0.0) -> bool:
        try:
            auto.take_screenshot()
            auto.perform_ocr()
        except Exception:                    # noqa: BLE001
            return False
        best = None
        for box, (t, sc) in (auto.ocr_result or []):
            if target in (t or ""):
                try:
                    tl, br = auto.calculate_text_position(box, False)
                except Exception:            # noqa: BLE001
                    continue
                cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
                if cy < min_y * 1080:
                    continue
                if best is None or float(sc) > best[0]:
                    best = (float(sc), cx, cy, t)
        if best is None:
            return False
        print(f"    点「{best[3]}」@({best[1]},{best[2]})")
        auto.click_element_with_pos(((best[1] - 5, best[2] - 5), (best[1] + 5, best[2] + 5)))
        return True

    t0 = time.monotonic()
    left_run = False
    ok = False
    try:
        print(f"  起始阶段 = {stage()!r}")

        # ① 打开暂停面板并点「暂离」（界面为准）
        for i in range(3):
            auto.press_key("esc")
            time.sleep(1.4)
            print(f"    第 {i + 1} 次 ESC 后：阶段={stage()!r}")
            if click_text("暂离"):
                left_run = True
                break
        if not left_run:
            print("  ⚠ 没找到「暂离」按钮 ⇒ 可能本来就在大厅/首页")

        # ② 等离开局内（阶段行消失）
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if not stage():
                break
            time.sleep(1.0)
        print(f"    离开局内后阶段={stage()!r}")

        # ③ 开始游戏 → 继续进度
        while time.monotonic() - t0 < args.timeout:
            st = stage()
            if "/13" in st:
                ok = True
                break
            if click_text("继续进度", min_y=0.30):
                time.sleep(7.0)
                continue
            if click_text("开始游戏"):
                time.sleep(4.0)
                continue
            # ★ 2026-11-28 17:1x：**不要**去点界面上的「差分宇宙」四个字 ——
            #   那样会打开手机菜单（实测把角色卡在手机里 2 分钟）。
            #   正确做法是对着世界里的终端按 F。
            print("    按 F（差分宇宙终端）")
            auto.press_key("f")
            time.sleep(3.5)
        print(f"  最终阶段 = {stage()!r}")
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("reset_position2 收尾")
        bridge.uninstall_bridge()

    # ④ 存证：现状 + 门框 + 画框
    try:
        from one_dragon.base.controller.pc_controller_base import PcControllerBase as _P

        c2 = _P(screenshot_method="mss")
        c2.game_win.win_title = "崩坏：星穹铁道"
        c2.init_game_win()
        bridge.install_bridge(c2)
        auto.take_screenshot()
        bgr = np.asarray(auto.screenshot)[:, :, :3]  # auto.screenshot 已是 BGR，别再转

        class _D:
            def detect_events(self):
                return []

        box = R._any_door_box(_D())
        vis = bgr.copy()
        if box:
            cv2.rectangle(vis, box[0], box[1], (0, 255, 0), 3)
            cv2.putText(vis, f"door w={R._door_width(box)}", (box[0][0], max(20, box[0][1] - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        out = PROJECT / "debug" / "shots" / "reset_verified.png"
        cv2.imwrite(str(out), vis)
        print(f"  门框 = {box}  宽 = {R._door_width(box)}px  → {out}")
    except Exception as exc:                 # noqa: BLE001
        print(f"  ⚠ 存证失败：{type(exc).__name__}: {exc}")
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("存证收尾")
            bridge.uninstall_bridge()
        except Exception:                    # noqa: BLE001
            pass

    print(f"  结果：{'成功' if ok else '失败'}，用时 {time.monotonic() - t0:.0f}s，真正暂离过={left_run}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
