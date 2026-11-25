"""探索探针：带**飞行记录器**的实地探路（只用于取证/标定，不作为正式流程）。

背景（2026-11-26 01:5x）：作者指出图片里的金框「F 事件」还没被互动；而我们自己在
铸造区里反复卡在"花坛/护栏角落"，360° 环视看不到任何可交互物 —— 缺的是**路径**。
本脚本用最笨但可观测的方式探路：

    for 每一轮：
        转 45° → 前进 N 秒（全程每 0.4 秒查 F 提示/标签/事件框）
        每 4 秒存一张**正确颜色**的截图（ctl 返回 RGB，存盘前转 BGR）

产出：
    debug/explore/<时间>_<序号>.png    连同 step 日志
    stdout                             每一步的 F/标签/事件框结论

用法::

    python tools\\dbg\\explore_probe.py --seconds 180 --walk 4
    python tools\\dbg\\explore_probe.py --seconds 60 --walk 2 --turn 0.31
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

OUT_DIR = PROJECT / "debug" / "explore"


def main() -> int:
    ap = argparse.ArgumentParser(description="探索探针（带飞行记录器）")
    ap.add_argument("--seconds", type=float, default=180.0, help="总时长")
    ap.add_argument("--walk", type=float, default=4.0, help="每段前进秒数")
    ap.add_argument("--turn", type=float, default=0.31, help="每轮转向量（0.31≈45°）")
    ap.add_argument("--shot-every", type=float, default=4.0, help="每隔多少秒存一张截图")
    ap.add_argument("--tag", default="", help="输出文件名标记")
    args = ap.parse_args()

    import cv2

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)
    du = DivergentUniverse()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    tag = f"_{args.tag}" if args.tag else ""

    def grab_bgr():
        rgb = ctl.get_screenshot()
        if rgb is None:
            return None
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)   # ★ ctl 返回 RGB，存盘必须转 BGR

    t0 = time.monotonic()
    last_shot = 0.0
    step = 0
    shot = 0
    hits: list[str] = []
    try:
        while time.monotonic() - t0 < args.seconds:
            step += 1
            # 关掉可能弹出的面板
            pos = runner._event_close_pos()
            if pos is not None:
                print(f"  [{time.monotonic()-t0:6.1f}s] 关闭面板 @{pos}")
                from sr_od.app.div_uni.m7a_compat import auto
                auto.click_element_with_pos(pos)
                time.sleep(1.0)
                continue

            f = runner._f_prompt_stable(2, 0.1)
            lab = runner._prompt_label()
            evs = du.detect_events() or []
            if f or evs:
                msg = f"  [{time.monotonic()-t0:6.1f}s] step{step}: F={f} 标签={lab!r} 事件框={evs[:2]}"
                print(msg)
                if f and lab:
                    hits.append(f"{step}:{lab}")
            # 前进（期间不断查 F，命中非台座就按）
            end = time.monotonic() + args.walk
            while time.monotonic() < end:
                if runner._f_prompt_stable(2, 0.12):
                    lab2 = runner._prompt_label()
                    if lab2 and not runner._is_craft_device(lab2):
                        print(f"  [{time.monotonic()-t0:6.1f}s] ★ 非台座提示 {lab2!r} ⇒ 按 F")
                        from sr_od.app.div_uni.m7a_compat import auto
                        auto.press_key("f")
                        time.sleep(1.5)
                        shot += 1
                        img = grab_bgr()
                        if img is not None:
                            cv2.imwrite(str(OUT_DIR / f"{stamp}{tag}_{shot:03d}_afterF.png"), img)
                        break
                time.sleep(0.4)
            runner._walk(0.6, sprint=False, stop_on_enemy=False)
            runner._turn_camera(args.turn)
            time.sleep(0.3)

            if time.monotonic() - last_shot >= args.shot_every:
                last_shot = time.monotonic()
                shot += 1
                img = grab_bgr()
                if img is not None:
                    cv2.imwrite(str(OUT_DIR / f"{stamp}{tag}_{shot:03d}.png"), img)
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("探索探针收尾")
        bridge.uninstall_bridge()

    print(f"\n  结束：{step} 步，截图 {shot} 张 → {OUT_DIR}")
    print(f"  命中的提示标签：{hits[:20]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
