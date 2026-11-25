"""**一步一探针**：每次只做一个动作，然后输出"带框注记的画面 + 状态摘要"。

用法（每步一条命令）::

    python tools\\dbg\\probe_step.py --reset                 # 重置位置（暂离→继续进度），只观测
    python tools\\dbg\\probe_step.py                          # 只观测（不做任何动作）
    python tools\\dbg\\probe_step.py --turn 0.5               # 转镜头（+右/−左，比例，1.0≈整屏）
    python tools\\dbg\\probe_step.py --walk 2.0               # 前进 2 秒
    python tools\\dbg\\probe_step.py --strafe d --walk 1.5    # 按住 W+D 侧移 1.5 秒
    python tools\\dbg\\probe_step.py --press-f                # 按一次 F（低频，只一次）
    python tools\\dbg\\probe_step.py --close-panel            # 点掉事件面板的关闭按钮

输出：
* ``debug/probe/<时间>_<动作>.png`` —— **正确颜色**（ctl 返回 RGB，存盘转 BGR），
  上面画出：事件框（黄框 + 序号）、画面中心十字、左上角状态条（阶段/局内/F/标签）；
* stdout —— 一行状态摘要：阶段行、是否局内、F 提示、提示标签、事件框坐标。

设计原则（2026-11-26 作者要求"先探针、再动作、一步一验"）：
**本工具每次只做一个动作**，绝不长跑；观测结果以图像为准，不靠猜。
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

OUT_DIR = PROJECT / "debug" / "probe"


def _rel_drag(dx: int, dy: int = 0, steps: int = 30, hold: float = 0.0) -> None:
    """用 **SendInput 相对位移** 做鼠标拖拽（按住左键 + 分步相对移动 + 松开）。

    为什么不用 ``drag_mouse``：实测它返回 True 但画面完全没转（绝对坐标跳变可能被
    游戏当成"指针瞬移"而非"拖拽"）。相对位移是游戏最认的方式（也是本机笔记里
    记过的：合成鼠标必须走 SendInput）。
    """
    import ctypes
    import time as _t
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004

    def send(dx_, dy_, flags):
        inp = INPUT(type=0, mi=MOUSEINPUT(dx_, dy_, 0, flags, 0, None))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    send(0, 0, MOUSEEVENTF_LEFTDOWN)
    if hold:
        _t.sleep(hold)
    for i in range(steps):
        send(int(dx / steps), int(dy / steps), MOUSEEVENTF_MOVE)
        _t.sleep(0.012)
    _t.sleep(0.05)
    send(0, 0, MOUSEEVENTF_LEFTUP)


def _ensure_foreground() -> bool:
    """把游戏窗口拉到前台并**校验**。

    ★ 2026-11-26 02:0x：实测 `drag_mouse` 返回 True 但画面完全没转 ——
      原因是游戏窗口不是前台（拖拽/点击落到了别的窗口上）。
      键盘有时仍能收到（游戏用 raw input），鼠标拖拽则完全无效，症状是"转视角没反应"。
    """
    import time as _t

    import win32gui

    wins: list[int] = []

    def _cb(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd) and "星穹铁道" in win32gui.GetWindowText(hwnd):
                wins.append(hwnd)
        except Exception:                    # noqa: BLE001
            pass

    win32gui.EnumWindows(_cb, None)
    if not wins:
        print("  ⚠ 没找到游戏窗口")
        return False
    hwnd = wins[0]
    for _ in range(3):
        if win32gui.GetForegroundWindow() == hwnd:
            print(f"  ✓ 游戏已是前台（hwnd={hwnd}）")
            return True
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception as exc:             # noqa: BLE001
            print(f"  ⚠ SetForegroundWindow 失败：{exc}")
        _t.sleep(0.4)
    ok = win32gui.GetForegroundWindow() == hwnd
    print(f"  {'✓' if ok else '✗'} 置前{'成功' if ok else '失败'}（hwnd={hwnd}）")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="一步一探针（每次只做一个动作）")
    ap.add_argument("--reset", action="store_true", help="先做一次 重置位置（暂离→继续进度）")
    ap.add_argument("--turn", type=float, default=0.0, help="转镜头比例（+右 / −左）")
    ap.add_argument("--walk", type=float, default=0.0, help="前进秒数")
    ap.add_argument("--strafe", default="", choices=["", "a", "d"], help="侧移方向")
    ap.add_argument("--back", type=float, default=0.0, help="后退秒数（按 S）")
    ap.add_argument("--click", nargs=2, type=int, default=None, metavar=("X", "Y"),
                    help="点击屏幕坐标（1920x1080 基准）")
    ap.add_argument("--key", default="", help="按一次指定键（f/space/enter/esc）")
    ap.add_argument("--press-f", action="store_true", help="按一次 F")
    ap.add_argument("--drag", nargs=2, type=float, default=None,
                    metavar=("X0", "X1"),
                    help="精确拖拽：归一化 x 从 X0 拖到 X1（y 固定 0.5），用于标定转向")
    ap.add_argument("--drag-duration", type=float, default=0.6, help="拖拽时长（秒）")
    ap.add_argument("--rel-drag", type=int, default=0, help="相对位移拖拽：横向像素（+右/−左）")
    ap.add_argument("--close-panel", action="store_true", help="点掉事件面板关闭按钮")
    ap.add_argument("--tag", default="", help="文件名标记")
    args = ap.parse_args()

    import cv2

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge, screen
    from sr_od.app.div_uni.m7a_port import runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    _ensure_foreground()

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)
    du = DivergentUniverse()

    actions: list[str] = []
    try:
        if args.reset:
            print("  === 重置位置（暂离 → 继续进度）===")
            ok = runner._our_re_enter(du, timeout=150)
            print(f"  重置结果：{ok!r}  阶段={runner._stage_text()!r}")
            actions.append("reset")
            time.sleep(2.0)

        if args.close_panel:
            pos = runner._event_close_pos()
            if pos is not None:
                auto.click_element_with_pos(pos)
                actions.append("closePanel")
                time.sleep(1.2)

        if args.rel_drag:
            _rel_drag(args.rel_drag)
            actions.append(f"reldrag{args.rel_drag:+d}")
            print(f"  相对拖拽 dx={args.rel_drag}")
            time.sleep(0.5)

        if args.drag:
            x0, x1 = float(args.drag[0]), float(args.drag[1])
            ok = auto.drag_mouse((x0, 0.5), (x1, 0.5), duration=args.drag_duration)
            actions.append(f"drag{x0:.2f}->{x1:.2f}")
            print(f"  drag_mouse(({x0:.2f},0.5),({x1:.2f},0.5)) 返回 {ok}")
            time.sleep(0.5)

        if args.turn:
            # 用 drag_mouse 直接转（分段 ≤0.17，居中拖动）
            sign = 1.0 if args.turn >= 0 else -1.0
            remain = abs(args.turn)
            while remain > 1e-6:
                d = min(0.17, remain) * sign
                x0 = 0.5 - d / 2
                auto.drag_mouse((x0, 0.5), (x0 + d, 0.5), duration=0.55)
                remain -= abs(d)
                time.sleep(0.2)
            actions.append(f"turn{args.turn:+.2f}")

        if args.walk:
            if args.strafe:
                runner._strafe_step(args.walk, args.strafe)
            else:
                runner._walk(args.walk, sprint=False, stop_on_enemy=False)
            actions.append(f"walk{args.walk:g}" + (f"+{args.strafe}" if args.strafe else ""))

        if args.back:
            from sr_od.app.div_uni.m7a_compat import auto as _auto

            _auto.press_key_down("s")
            try:
                time.sleep(args.back)
            finally:
                _auto.press_key_up("s")
            actions.append(f"back{args.back:g}")

        if args.click:
            cx_, cy_ = int(args.click[0]), int(args.click[1])
            auto.click_element_with_pos(((cx_ - 3, cy_ - 3), (cx_ + 3, cy_ + 3)))
            actions.append(f"click({cx_},{cy_})")
            time.sleep(1.2)

        if args.key:
            auto.press_key(args.key)
            actions.append(f"key:{args.key}")
            time.sleep(1.2)

        if args.press_f:
            auto.press_key("f")
            actions.append("pressF")
            time.sleep(1.5)
    finally:
        b = bridge.current_input()
        if b:
            b.release_all_keys("probe_step 收尾")

    # ---- 观测 ----
    rgb = ctl.get_screenshot()
    if rgb is None:
        print("✗ 取不到画面")
        bridge.uninstall_bridge()
        return 2
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    f_ok = runner._f_prompt_stable(2, 0.1)
    lab = runner._prompt_label()
    evs = du.detect_events() or []
    stage = runner._stage_text()
    in_run = screen.is_in_run()

    # 画框 + 中心十字
    vis = bgr.copy()
    h, w = vis.shape[:2]
    cv2.line(vis, (w // 2 - 60, h // 2), (w // 2 + 60, h // 2), (0, 255, 255), 2)
    cv2.line(vis, (w // 2, h // 2 - 60), (w // 2, h // 2 + 60), (0, 255, 255), 2)
    for idx, b in enumerate(evs):
        (x1, y1), (x2, y2) = b
        cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 6)
        cv2.putText(vis, f"EV{idx} cx={(x1+x2)//2}", (max(4, x1), max(24, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
    # 状态条
    bar = f"stage={stage!r} in_run={in_run} F={int(bool(f_ok))} label={lab!r} action={','.join(actions) or 'none'}"
    cv2.rectangle(vis, (0, 0), (w, 46), (0, 0, 0), -1)
    cv2.putText(vis, bar[:118], (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (255, 255, 255), 2)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%H%M%S") + "_" + (args.tag or (actions[-1] if actions else "observe")) + ".png"
    out = OUT_DIR / name
    cv2.imwrite(str(out), vis)

    print(f"  画面：{out}")
    print(f"  阶段行={stage!r}  局内={in_run}")
    print(f"  F提示={f_ok}  提示标签={lab!r}")
    print(f"  事件框={evs}")
    bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
