# -*- coding: utf-8 -*-
"""**界面素材采集**：把重置流程经过的每个界面都存成离线测试用例。

作者 2026-11-30：「能不能把这几张图作为测试用例先跑一遍啊」
—— 所以这里按重置流程走一遍，每一步抓一帧存成
`debug/fixtures/ui/<期望状态>__<说明>.png`，之后就能用
`python -m pytest tests/test_ui_states.py` 离线回归（不再需要开游戏）。

用法：
    python tools/dbg/ui_capture.py            # 走一遍并保存缺失的用例
慎用：会真实按键（ESC/点击），请在游戏处于局内时运行。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "ui"
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import cv2
    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import runner as R

    FIXTURES.mkdir(parents=True, exist_ok=True)
    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    saved: list[str] = []

    def snap(tag: str) -> str:
        frame = R._frame_grab()
        kind = R._screen_kind(frame)
        name = f"{kind}__{tag}.png"
        path = FIXTURES / name
        if frame is not None:
            ok, buf = cv2.imencode(".png", frame)
            if ok:
                buf.tofile(str(path))          # ★ 中文路径：用 tofile，不用 imwrite
                saved.append(name)
                print(f"  已保存 {name}（当场判定={kind}）", flush=True)
        return kind

    try:
        R._ensure_foreground()
        print("  起始：", R._screen_kind(), flush=True)
        if R._screen_kind() != "in_run":
            print("  ! 当前不在局内，先确保回到局内再采", flush=True)
            return 1
        snap("局内_奖励区")

        R._send_key_raw("esc", up=False); time.sleep(0.05); R._send_key_raw("esc", up=True)
        time.sleep(1.5)
        snap("暂停面板")

        R._click_reset_button("暂离", R.RESET_CROP_PAUSE_WIDE)
        time.sleep(4.0)
        snap("暂离之后")

        rows = R._ocr_frame_norm()
        txt = "".join(t for (t, _x, _y) in rows)
        if "差分宇宙" in txt:
            R._send_key_raw("f", up=False); time.sleep(0.05); R._send_key_raw("f", up=True)
            time.sleep(3.0)
            snap("按F进入差分宇宙")

        R._click_reset_button("开始游戏", (0.0, 0.0, 1.0, 1.0))
        time.sleep(2.5)
        snap("模式选择")

        R._click_reset_button("继续进度", (0.0, 0.0, 1.0, 1.0))
        time.sleep(2.0)
        snap("继续进度弹窗")

        R._click_reset_button("确认", (0.0, 0.0, 1.0, 1.0))
        time.sleep(6.0)
        snap("确认之后")
    finally:
        bridge.uninstall_bridge()
    print(f"  共保存 {len(saved)} 张：{saved}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
