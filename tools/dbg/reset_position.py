"""重置位置（作者定义：ESC → 暂离 → 开始游戏 → 继续进度）。

为什么要单独做成工具
--------------------
作者 2026-11-15 明确：「重置」/「重置位置」**唯一含义**就是暂离并重新进入；并且要求
**改完脚本 → 先重置 → 再跑**，因为重置能把残缺状态（面板卡住/镜头歪/战斗残留）清干净。

实测路径（2026-11-28）：
  局内按 ESC → 暂停面板「暂离」→ 大厅 → 差分宇宙首页「开始游戏」→ 模式选择「继续进度」

用法::

    python tools\\dbg\\reset_position.py
    python tools\\dbg\\reset_position.py --expect "4/13"     # 回到指定阶段才算成功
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
LABEL_CROP = (0.50, 0.55, 0.22, 0.06)


def main() -> int:
    ap = argparse.ArgumentParser(description="重置位置（暂离并重新进入）")
    ap.add_argument("--expect", default="", help="期望回到的阶段片段，如 4/13")
    ap.add_argument("--timeout", type=float, default=90.0)
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    def txt(crop) -> str:
        try:
            auto.take_screenshot()
            return (auto.get_single_line_text(crop=crop, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    def click_text(target: str, min_y: float = 0.0) -> bool:
        try:
            auto.take_screenshot()
            auto.perform_ocr()
        except Exception:                    # noqa: BLE001
            return False
        best = None
        for box, (t, score) in (auto.ocr_result or []):
            if target in (t or ""):
                try:
                    tl, br = auto.calculate_text_position(box, False)
                except Exception:            # noqa: BLE001
                    continue
                cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
                if cy < min_y * 1080:
                    continue
                if best is None or float(score) > best[0]:
                    best = (float(score), cx, cy, t)
        if best is None:
            return False
        print(f"    点「{best[3]}」@({best[1]},{best[2]})")
        auto.click_element_with_pos(((best[1] - 5, best[2] - 5), (best[1] + 5, best[2] + 5)))
        return True

    started = time.monotonic()
    ok = False
    try:
        print(f"  重置位置：当前阶段 = {txt(STAGE_CROP)!r}")
        # ① 暂离
        if "/13" in txt(STAGE_CROP):
            auto.press_key("esc")
            time.sleep(1.5)
            if not click_text("暂离"):
                auto.press_key("esc")
                time.sleep(1.2)
                click_text("暂离")
            time.sleep(6.0)

        # ② 回到续档屏再进局
        while time.monotonic() - started < args.timeout:
            stage = txt(STAGE_CROP)
            if "/13" in stage:
                ok = True if not args.expect else (args.expect in stage)
                print(f"  阶段 = {stage!r}")
                if ok:
                    break
            lab = txt(LABEL_CROP)
            if "差分宇宙" in lab:
                print("  终端前 ⇒ 按 F")
                auto.press_key("f")
                time.sleep(3.5)
                continue
            if click_text("开始游戏") or click_text("继续进度", min_y=0.4):
                time.sleep(4.0)
                continue
            print("  未在预期界面 ⇒ ESC 清面板")
            auto.press_key("esc")
            time.sleep(1.2)
    finally:
        # 收尾必须释放所有按键：曾因强杀进程导致 w/shift 卡住
        try:
            from sr_od.app.div_uni.m7a_port.asud import _io
            _io.release_all()
        except Exception:                    # noqa: BLE001
            pass
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("reset_position 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()

    print(f"  重置{'成功' if ok else '未完成'}，用时 {time.monotonic() - started:.0f}s，阶段 = {txt(STAGE_CROP)!r}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
