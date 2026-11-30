# -*- coding: utf-8 -*-
"""**HUD 常驻**：把"我现在在干什么"显示在游戏画面底部，远程也能看到。

作者 2026-11-30：远程（UU 视频通道）看不到用 `WDA_EXCLUDEFROMCAPTURE` 隐藏的窗口 ⇒
改成"画在画面里 + 识别时抹掉"：HUD 正常绘制，`_frame_grab()` 用 `hud.mask_rect()` 涂黑同一块，
所以 OCR/模板/门检测仍然只看到干净的游戏画面。

用法（单独跑，配合实机调试）：
    python tools/dbg/hud_daemon.py            # 常驻，Ctrl+C 退出
    python tools/dbg/hud_daemon.py --secs 60  # 只跑 60 秒

它会实时显示：当前界面状态 / 该做什么 / 最近 3 条细节。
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
    ap.add_argument("--secs", type=float, default=0.0, help="运行时长（0=永久）")
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R
    from sr_od.app.div_uni.m7a_port import hud

    print("  HUD 常驻启动（Ctrl+C 退出）", flush=True)
    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    action_of = {
        "in_run": "找事件 / 找门（只按 W + FINE 微调）",
        "pause": "继续跑⇒ESC 回局内；重置⇒点「暂离」",
        "du_home": "点「继续进度」或「开始游戏」",
        "du_mode_select": "点「继续进度」",
        "du_confirm": "点「确认」",
        "reward_panel": "点右上角 X 关闭奖励面板",
        "guide": "指南：星球图标 → 差分宇宙 → 前往参与",
        "phone_menu": "ESC 一次关掉手机菜单",
        "world_entrance": "按 F 进差分宇宙",
        "unknown": "什么都不做，只等待（fail-closed）",
    }
    t0 = time.time()
    try:
        while True:
            frame = R._frame_grab()
            kind = R._screen_kind(frame) if frame is not None else "unknown"
            stage = ""
            try:
                stage = R._stage_text() or ""
            except Exception:                    # noqa: BLE001
                pass
            titles = []
            try:
                titles = R._find_event_titles(bgr=frame) if frame is not None else []
            except Exception:                    # noqa: BLE001
                pass
            hud.set(kind, action_of.get(kind, "—"),
                    f"阶段={stage or '无'}  事件标题牌={len(titles)}  "
                    f"{time.strftime('%H:%M:%S')}")
            print(f"  {time.strftime('%H:%M:%S')} {kind:14} {action_of.get(kind, '')}", flush=True)
            if args.secs and time.time() - t0 >= args.secs:
                break
            time.sleep(max(0.5, args.interval))
    except KeyboardInterrupt:
        pass
    finally:
        try:
            hud.set("—", "HUD 已停止")
        except Exception:                        # noqa: BLE001
            pass
        bridge.uninstall_bridge()
    print("  HUD 常驻结束", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
