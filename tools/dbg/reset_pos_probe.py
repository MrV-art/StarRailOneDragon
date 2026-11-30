"""验证「暂离 → 继续进度」到底**会不会重置角色位置**（作者 2026-11-28 19:5x 要求）。

背景
----
M7A 源码注释说战术退出是「让角色面向下一层入口」；我们项目笔记里也写过
「暂离+重进是按游戏记忆恢复位置，不是传送回起点」。**两种说法矛盾**，
而它直接决定"过区路线"该怎么写，所以必须用实验定案。

本脚本做一次对照实验：
1. 记录**重置前**的现场（阶段 / 界面 / 门框 / 整帧）；
2. （可选）先按住 W 走若干秒，把角色**带离**当前站位；
3. 跑**闭环重置**（ESC→暂离→F 终端→开始游戏→继续进度），并记录界面轨迹；
4. 记录**重置后**的现场；
5. 用相位相关量"重置前后画面平移量"：≈0 说明**位置被恢复**（没回起点），
   明显偏移说明**位置被重置**（回到入口/面向出口）。

用法::

    python tools\\dbg\\reset_pos_probe.py --walk 0  --tag a
    python tools\\dbg\\reset_pos_probe.py --walk 3  --tag b
    python tools\\dbg\\reset_pos_probe.py --walk 6  --tag c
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
OUT = PROJECT / "debug" / "shots"


def main() -> int:
    ap = argparse.ArgumentParser(description="暂离是否重置位置：对照实验")
    ap.add_argument("--walk", type=float, default=0.0, help="重置前先直走几秒（把角色带离原位）")
    ap.add_argument("--tag", default="x")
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

    class _D:
        def detect_events(self):
            return []

    def snap(tag: str):
        auto.take_screenshot()
        bgr = np.asarray(auto.screenshot).copy()      # 已是 BGR
        p = OUT / f"resetprobe_{args.tag}_{tag}.png"
        cv2.imwrite(str(p), bgr)
        row = {
            "frame": bgr,
            "path": p,
            "stage": R._ocr_line(R.RESET_CROP_STAGE),
            "kind": R._screen_kind(),
            "door": None,
            "door_w": 0,
        }
        try:
            row["door"] = R._find_door_by_eyes(bgr=bgr)
            row["door_w"] = R._door_width(row["door"])
        except Exception:                    # noqa: BLE001
            pass
        return row

    # 记录界面轨迹（验证"确实暂离过"）
    trail: list[str] = []
    real_kind = R._screen_kind

    def kind_spy():
        k = real_kind()
        if not trail or trail[-1] != k:
            trail.append(k)
        return k

    R._screen_kind = kind_spy
    try:
        # ★ 先归一现场：若卡在暂停面板，按 ESC 关掉，确保基准图是"世界画面"。
        #   （第一版没做这步，基准图是 pause 面板，与重置后的世界画面比较毫无意义。）
        for _ in range(3):
            k0 = real_kind()
            if k0 == "in_run":
                break
            if k0 == "pause":
                auto.press_key("esc")
                time.sleep(1.2)
            else:
                time.sleep(0.8)
        before_move = snap("00_start")
        print(f"  起始：阶段={before_move['stage']!r} 界面={before_move['kind']} "
              f"门={before_move['door']} 宽={before_move['door_w']}")

        if args.walk > 0:
            print(f"  先直走 {args.walk:.1f} 秒把角色带离原位…")
            auto.press_key_down("w")
            auto.press_key_down("shift")
            time.sleep(args.walk)
            auto.press_key_up("w")
            auto.press_key_up("shift")
            time.sleep(0.5)

        before = snap("01_before_reset")
        print(f"  重置前：阶段={before['stage']!r} 界面={before['kind']} "
              f"门={before['door']} 宽={before['door_w']}")

        t0 = time.monotonic()
        ok, detail = R._reset_position_closed(timeout=90.0)
        dt = time.monotonic() - t0
        print(f"  闭环重置：{'成功' if ok else '失败'} {dt:.1f}s  {detail!r}")
        print(f"  界面轨迹：{trail}")

        after = snap("02_after_reset")
        print(f"  重置后：阶段={after['stage']!r} 界面={after['kind']} "
              f"门={after['door']} 宽={after['door_w']}")

        # 量化"位置是否变化"
        dx_s, dy_s, resp_s = R._frame_shift(before_move["frame"], after["frame"])
        dx, dy, resp = R._frame_shift(before["frame"], after["frame"])
        print(f"  起点   vs 重置后：位移={(dx_s * dx_s + dy_s * dy_s) ** 0.5:.1f}px resp={resp_s:.2f}")
        print(f"  走开后 vs 重置后：位移={(dx * dx + dy * dy) ** 0.5:.1f}px resp={resp:.2f}")
        _sig = R._sig_diff(R._screen_sig(), R._screen_sig()) if False else None
        print(f"  重置前后画面：相位 dx={dx:.1f} dy={dy:.1f} resp={resp:.2f} "
              f"位移={(dx * dx + dy * dy) ** 0.5:.1f}px")
        print(f"  判定：{'位置被重置（画面明显不同）' if ((dx * dx + dy * dy) ** 0.5 > 40 or resp < 0.2) else '画面几乎一致（位置被恢复）'}")

        # 拼对照图
        h = 420
        def _tile(img, label):
            v = cv2.resize(img, (int(img.shape[1] * h / img.shape[0]), h))
            cv2.rectangle(v, (0, 0), (v.shape[1], 26), (0, 0, 0), -1)
            cv2.putText(v, label, (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            return v
        sheet = np.hstack([
            _tile(before_move["frame"], "start"),
            _tile(before["frame"], "before reset"),
            _tile(after["frame"], "after reset"),
        ])
        p = OUT / f"resetprobe_{args.tag}_compare.png"
        cv2.imwrite(str(p), sheet)
        print(f"  对照图 → {p}")
    finally:
        R._screen_kind = real_kind
        b = bridge.current_input()
        if b:
            b.release_all_keys("reset_pos_probe 收尾")
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
