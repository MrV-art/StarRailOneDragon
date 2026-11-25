"""把**差分宇宙事件页**翻到底（逐页点击 ▼ 并留证）。

用途（2026-11-26 02:0x 取证确认）：
    事件界面的结构是 —— 左：事件画框；右：`模拟宇宙` 文本若干段；右下角：**向下箭头 ▼**。
    每点一次 ▼ 文本推进一页；到最后会出现选项/奖励，然后回到局内（阶段行恢复）。

用法::

    python tools\\dbg\\event_walkthrough.py                 # 翻到底，最多 10 页
    python tools\\dbg\\event_walkthrough.py --max 6 --tag ev

产出：``debug/event/<时间>_p<页>.png``（**正确颜色**）+ 一张拼图 ``..._sheet.png``。
结束判据：阶段行重新出现（说明事件已结束回到局内）或页数用尽。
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

OUT_DIR = PROJECT / "debug" / "event"

#: 事件页右下角的「向下箭头 ▼」按钮（1920x1080 基准，实测 (1585, 719) 可推进）
NEXT_BTN = (1585, 719)


def main() -> int:
    ap = argparse.ArgumentParser(description="差分宇宙事件页翻页取证")
    ap.add_argument("--max", type=int, default=10, help="最多点几页")
    ap.add_argument("--interval", type=float, default=1.4, help="每页间隔秒数")
    ap.add_argument("--tag", default="", help="文件名标记")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    tag = f"_{args.tag}" if args.tag else ""
    frames: list[tuple[str, "np.ndarray"]] = []

    def snap(label: str) -> None:
        rgb = ctl.get_screenshot()
        if rgb is None:
            return
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        path = OUT_DIR / f"{stamp}{tag}_{label}.png"
        cv2.imwrite(str(path), bgr)
        frames.append((label, bgr))
        print(f"  页面 {label}: {path}")

    try:
        snap("p0")
        for page in range(1, args.max + 1):
            stage = runner._stage_text()
            if stage:
                print(f"  第 {page} 页前阶段行已恢复（{stage!r}）⇒ 事件已结束")
                break
            auto.click_element_with_pos(((NEXT_BTN[0] - 3, NEXT_BTN[1] - 3),
                                        (NEXT_BTN[0] + 3, NEXT_BTN[1] + 3)))
            time.sleep(args.interval)
            snap(f"p{page}")
            # 事件结束后阶段行会重新出现
            if runner._stage_text():
                print(f"  点完第 {page} 页后阶段行恢复 ⇒ 事件结束")
                break
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("event_walkthrough 收尾")

    # 拼图
    if frames:
        cols = 3
        th = max(f.shape[0] for _, f in frames) // 4
        tw = max(f.shape[1] for _, f in frames) // 4
        rows = (len(frames) + cols - 1) // cols
        sheet = np.zeros((rows * (th + 24), cols * (tw + 6), 3), np.uint8)
        for i, (label, f) in enumerate(frames):
            vis = cv2.resize(f, (tw, th), interpolation=cv2.INTER_AREA)
            canvas = cv2.copyMakeBorder(vis, 24, 0, 0, 0, cv2.BORDER_CONSTANT, value=(20, 20, 20))
            cv2.putText(canvas, label, (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (240, 240, 240), 1)
            r, c = divmod(i, cols)
            y, x = r * (th + 24), c * (tw + 6)
            sheet[y:y + canvas.shape[0], x:x + canvas.shape[1]] = canvas
        out = OUT_DIR / f"{stamp}{tag}_sheet.png"
        cv2.imwrite(str(out), sheet)
        print(f"  拼图：{out}")

    print(f"  阶段行：{runner._stage_text()!r}")
    bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
