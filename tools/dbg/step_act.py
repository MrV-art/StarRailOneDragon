# -*- coding: utf-8 -*-
"""**单步调试**：一次只走一步，每步都把「甲 态 / 乙 见 / 丙 作」写进状态卡。

作者 2026-11-30：「先 A（给步进模式加 --act：每步只做一个动作），等我看完再考虑怎么修」

和 `step_tick.py`（纯观察）的区别：
  · `--act center`   只做**一次**居中（把事件候选/画框转到画面中心，最多 2 轮）
  · `--act walk`     只走**一小段**（默认 0.6 秒 W），然后立刻停下
  · `--act f`        只按**一次** F（会先过白名单再按）
  · `--act esc`      只按一次 ESC
  · `--act click:确认` 只点一次某个文字按钮（精确匹配，失败就报）
  每一步结束都会重新判一次界面并刷新卡片，然后**退出**（真的“单步”）。

用法：
    python tools/dbg/step_act.py --act observe          # 只判定
    python tools/dbg/step_act.py --act center           # 居中一步
    python tools/dbg/step_act.py --act walk --seconds 1.0
    python tools/dbg/step_act.py --act click:确认
    python tools/dbg/step_act.py --act f --label 事件 --yes   # 真的按 F
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", default="observe",
                    help="observe / center / walk / f / esc / click:<文字>")
    ap.add_argument("--seconds", type=float, default=0.6, help="walk 的时长")
    ap.add_argument("--label", default="", help="按 F 时用的标签（用于白名单检查）")
    ap.add_argument("--yes", action="store_true", help="真的要动手（否则只打印计划）")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import dbg
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    mapping = getattr(R, "_NEXT_ACTION", {})

    def snap(tag: str) -> str:
        frame = R._frame_grab()
        kind = R._screen_kind(frame) if frame is not None else "unknown"
        stage = ""
        try:
            stage = R._stage_text() or ""
        except Exception:                        # noqa: BLE001
            pass
        titles = R._find_event_titles(bgr=frame) if frame is not None else []
        boxes = ET.find_event_boxes(frame) if frame is not None else []
        seen = (f"[{tag}] 阶段={stage or '无'} 标题牌={len(titles)} 画框={len(boxes)}"
                f" 框={[[int(v) for p1 in b for v in p1] for b in boxes][:2]}")
        nxt = mapping.get(kind, "（未登记）")
        dbg.set_view(kind=kind, seen=seen, next_action=nxt)
        dbg.decide("step_act", phase=tag, act=args.act)
        print(f"  甲 {kind} | 乙 {seen} | 丙 {nxt}", flush=True)
        return kind

    try:
        R._ensure_foreground()
        snap("动作前")
        act = args.act.strip()
        plan = ""
        if act == "observe":
            print("  （只判定，不动作）")
        elif act == "center":
            boxes = ET.find_event_boxes(R._frame_grab())
            if not boxes:
                plan = "没有画框 ⇒ 需要先 --act observe 看乙，或小步转向"
            else:
                plan = f"居中一步（画框 {len(boxes)} 个）"
                if args.yes:
                    ok = R._rotate_feature_to_center(
                        lambda: (ET.find_event_boxes(R._frame_grab()) or [None])[0],
                        tol_ratio=0.015, max_iters=2, iter_cap=2,
                        label="单步居中")
                    print(f"  居中结果 = {ok}")
        elif act == "walk":
            plan = f"按 W {args.seconds:.1f} 秒"
            if args.yes:
                R._send_key_raw("w", up=False)
                time.sleep(max(0.1, args.seconds))
                R._send_key_raw("w", up=True)
                print("  已走一步并松开 W")
        elif act == "f":
            plan = f"按一次 F（标签={args.label!r}）"
            if args.yes:
                ok = R._press_f_series(key0=None, label_hint=args.label or None)
                print(f"  按 F 结果 = {ok}")
        elif act == "esc":
            plan = "按一次 ESC"
            if args.yes:
                R._send_key_raw("esc", up=False)
                time.sleep(0.05)
                R._send_key_raw("esc", up=True)
                print("  已发送 ESC")
        elif act.startswith("click:"):
            text = act.split(":", 1)[1]
            plan = f"点一次「{text}」（精确匹配）"
            if args.yes:
                ok = R._click_reset_button(text, (0.0, 0.0, 1.0, 1.0))
                print(f"  点击结果 = {ok}")
        else:
            plan = f"未知动作 {act!r}"
        if plan:
            print(f"  计划：{plan}" + ("" if args.yes else "（没加 --yes，未执行）"), flush=True)
        time.sleep(0.8)
        snap("动作后")
    finally:
        try:
            R._send_key_raw("w", up=True)
        except Exception:                        # noqa: BLE001
            pass
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    sys.exit(main())
