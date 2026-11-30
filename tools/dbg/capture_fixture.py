"""采集一个 fixtures 正例：在**当前分辨率**下走到随意门前，等到 F 提示出现时存帧。

用途：补 `1080p` 组"门 + F 提示"的正例（当前 4k 组已有 3 个正例，1080p 组只有负例 +
一个"大框不是门"的已知限制）。因为 F 提示的可用窗口实测只有约 0.9 秒，所以采集时
**只读轮询**（0.2 秒一次 `_f_prompt()`，只检测不按键），命中即存帧。

纪律（本机约定）
----------------
* **不按 F**：这个脚本只负责"走过去 + 看提示 + 存帧"，交互留给人工或既有流程；
* 不并发截图：所有取帧走 `tools/dbg` 的 CaptureGate（脚本内部 attach 了 session）；
* 退出必释放按键（try/finally + 桥的 release_all_keys）；
* 需要游戏正在运行并且**已在差分宇宙局内**（不在局内会尝试 ensure_ready 进局）。

用法::

    python tools\\dbg\\capture_fixture.py --name 1080p_door_prompt_x1 --max-seconds 180
    python tools\\dbg\\capture_fixture.py --name xxx --dry-run     # 只检查环境，不动角色

产出：
    tools/dbg/fixtures/<name>/frame.png     （命中的那一帧，1920x1080 归一化）
    tools/dbg/fixtures/<name>/expect.json   （按实测值生成初稿，**需人工看帧确认**）
    debug/sessions/<...>/                   （整段过程录像，便于回放复盘）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

import dbg  # noqa: E402


def _controller():
    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        raise SystemExit("找不到游戏窗口（先把游戏开起来）")
    return ctl


def _walk(seconds: float) -> None:
    from sr_od.app.div_uni.m7a_compat import auto

    auto.press_key_down("w")
    auto.press_key_down("shift")
    try:
        time.sleep(seconds)
    finally:
        auto.press_key_up("w")
        auto.press_key_up("shift")


def main() -> int:
    ap = argparse.ArgumentParser(description="采集一个 F 提示正例 fixtures")
    ap.add_argument("--name", required=True, help="fixtures 目录名，如 1080p_door_prompt_x1")
    ap.add_argument("--max-seconds", type=float, default=180.0)
    ap.add_argument("--source", default="1080p", help="写进 expect.json 的 source 标签")
    ap.add_argument("--note", default="", help="写进 expect.json 的说明")
    ap.add_argument("--dry-run", action="store_true", help="只检查环境与阶段，不动角色")
    args = ap.parse_args()

    from sr_od.app.div_uni.m7a_compat import screen, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import entry, runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    ctl = _controller()
    out_dir = HERE / "fixtures" / args.name
    out_dir.mkdir(parents=True, exist_ok=True)

    # 用 M0 的 gate 包住截图（唯一截图入口），并把整段过程录下来
    _sess = dbg.attach(ctl, name=f"capture-{args.name}", fps=2.0,
                      note=f"采集 fixtures：{args.name}")
    bridge.install_bridge(ctl)
    entry.install_entry_hook()
    du = DivergentUniverse()
    saved = False
    try:
        print(f"  窗口分辨率（真实）：{dbg.attach.__module__} 已挂载")
        print(f"  起始界面={screen.current_screen(refresh=True)!r} 局内={screen.is_in_run()}")
        if args.dry_run:
            print("  dry-run：只做环境检查，不动角色")
            return 0
        if not screen.is_in_run():
            print("  不在局内 ⇒ 尝试进局…")
            if not runner.ensure_ready(ctl, enter_run=True):
                print("  ✗ 未能进局")
                return 1
            print(f"  进局后：阶段={runner._stage_text()!r}")
        print(f"  阶段={runner._stage_text()!r}  开始找门（不按 F，只读轮询）")

        deadline = time.monotonic() + args.max_seconds
        turn = 1.0
        hits = 0
        while time.monotonic() < deadline:
            if runner._f_prompt():
                frame = ctl.get_screenshot()
                if frame is not None:
                    cv2.imwrite(str(out_dir / "frame.png"), frame)
                    hits += 1
                    print(f"  ✓ 命中 F 提示 ⇒ 已存帧（第 {hits} 次）")
                    dbg.event("note", text=f"fixtures 命中：{args.name}")
                    break
            box = runner._door_box(du)
            if box:
                _turn_to_door_soft(du, box)
                _walk(0.5)
            else:
                from sr_od.app.div_uni.m7a_compat import auto

                auto.drag_mouse((0.5, 0.5), (0.5 + 0.18 * turn, 0.5), duration=0.3)
                turn = -turn
                time.sleep(0.2)
        saved = hits > 0
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("采集结束收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        info = dbg.detach()
        print(f"  录像：{info and info.get('dir')}  回放：{info and info.get('replay')}")

    if not saved:
        print("  ✗ 超时未等到 F 提示（可加大 --max-seconds 再试，或先确认角色在随意门所在区域）")
        return 2

    # 用识别器层按实测值生成 expect.json 初稿（需人工看帧确认）
    from dbg import detectors

    img = cv2.imread(str(out_dir / "frame.png"))
    res = detectors.detect_all(img)
    stage = res["stage"]
    expect = {
        "stage_ok": bool(stage["ok"]),
        "door_ok": bool(res["door"]["ok"]),
        "f_prompt": bool(res["f_prompt"]["ok"]),
        "door_icon": bool(res["door_icon"]["ok"]),
        "enemy": bool(res["enemy"]["ok"]),
    }
    if stage.get("key"):
        expect["stage_contains"] = stage["key"][3]
    if res["f_prompt"]["ok"]:
        expect["f_score_min"] = round(res["f_prompt"]["score"] - 0.05, 3)
    doc = {
        "name": args.name,
        "source": args.source,
        "note": args.note or "capture_fixture 采集；必须人工看帧确认后再提交",
        "verify": "captured-unreviewed",
        "expect": expect,
    }
    (out_dir / "expect.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  fixtures 已写入：{out_dir}")
    print(f"    阶段={stage['stage']!r} door={expect['door_ok']} f={expect['f_prompt']}"
          f" icon={expect['door_icon']} enemy={expect['enemy']}")
    print("  ⚠ expect.json 是实测初稿，verify=captured-unreviewed；**看过 frame.png 后**再改 verify/note")
    return 0


def _turn_to_door_soft(du, box, steps: int = 2) -> None:
    """把镜头转向门（复用 runner 的实现，避免两套逻辑漂移）。"""
    from sr_od.app.div_uni.m7a_port import runner

    try:
        runner._turn_to_door(du, box, max_steps=steps)
    except Exception:                        # noqa: BLE001
        pass


if __name__ == "__main__":
    raise SystemExit(main())
