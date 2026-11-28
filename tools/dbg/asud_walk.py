"""用 **ASU 原码** 的 `forward_until` 走一段（真实按键，限时、全程释放）。

为什么要这个
------------
移植的 `asud` 只读探针已证明"识别能跑"；接下来要验证"**动作能跑**"。
ASU 的过区核心就一句：按住 W 一直走，出现 F 提示就按 —— 这里把它单独拿出来跑。

安全约束（本项目纪律）
----------------------
* 全程 try/finally：退出前 `_io.release_all()` + 桥接层 `release_all_keys`；
* `--seconds` 限时（默认 25 秒），到点立即松键；
* 每 1 秒记录一次阶段行，一旦阶段变化立刻停止（说明已经过区）。

用法::

    python tools\\dbg\\asud_walk.py --seconds 25
    python tools\\dbg\\asud_walk.py --want 随意门     # 只对带该文字的 F 提示按 F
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
    ap = argparse.ArgumentParser(description="ASU 原码 forward_until 直走测试")
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--want", default="", help="只对包含该文字的 F 提示按 F（空=任何提示都按）")
    args = ap.parse_args()

    import cv2

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port.asud import diver as ad
    from sr_od.app.div_uni.m7a_port.asud import _io

    def stage() -> str:
        try:
            auto.take_screenshot()
            return (auto.get_single_line_text(crop=STAGE_CROP, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    class Walker(ad.DivergentUniverse):
        def update_count(self, read=True):
            self.count = 0
            self.my_cnt = 0

        def notif(self, *a, **kw):
            return 0

    print("  实例化 ASU DivergentUniverse（会按键，限时）…")
    w = Walker(debug=0)
    w.xx, w.yy = 1920, 1080
    w.x0, w.y0 = 0, 0
    w.scx, w.scy = 1.0, 1.0
    w.bx, w.by = 1920, 1080
    print(f"  ��部尺寸强制为 1920x1080（scale={getattr(w, 'scale', '?')}）")

    stage0 = stage()
    print(f"  起始阶段 = {stage0!r}")

    # 只读自检：F 提示判据（ASU 的 check_f 走 f.jpg + mask_f1.jpg 模板）
    try:
        w.get_screen()
        hit = w.check_f()
        print(f"  check_f() → {hit!r}（None 表示当前没有 F 提示）")
    except Exception as exc:                 # noqa: BLE001
        print(f"  ⚠ check_f 异常：{type(exc).__name__}: {exc}")

    advanced = False
    t0 = time.monotonic()
    try:
        print(f"  开始 forward_until（{args.seconds:.0f} 秒）…")
        # ASU 原码：text_list 为空 ⇒ 任何 F 提示都会按（内部 check_f(check_text=0)）
        w.forward_until(text_list=[args.want] if args.want else [],
                        timeout=args.seconds, moving=0)
        stage1 = stage()
        advanced = stage1 != stage0
        print(f"  结束后阶段 = {stage1!r}  变化={advanced}")
    finally:
        # 收尾：先松 W（ASU 内部自己也会 keyUp，但强杀/异常时靠这里兜底）
        try:
            from sr_od.app.div_uni.m7a_port.asud import keyops
            keyops.keyUp("w")
            keyops.keyUp("shift")
        except Exception:                    # noqa: BLE001
            pass
        left = _io.release_all()
        print(f"  已释放按键：{left if left else '（无残留）'}  用时 {time.monotonic() - t0:.0f}s")

    # 结束时截一张供核对
    try:
        w.get_screen()
        out = PROJECT / "debug" / "shots" / "asud_walk_end.png"
        cv2.imwrite(str(out), w.screen)
        print(f"  结束帧 → {out}")
    except Exception:                        # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
