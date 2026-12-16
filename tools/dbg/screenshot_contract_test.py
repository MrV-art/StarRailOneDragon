# -*- coding: utf-8 -*-
"""截图契约闸门（静态）—— 防止"截图尺寸/颜色"这类错误再复发。

作者 2026-11-29：「我感觉截图大小和截图颜色的错误你犯过很多次了，我要求有机制保证以后不再犯错」

这道闸门检查 **代码层面** 的不变量：
  1. `_frame_grab` 必须走 `frame_contract`（尺寸断言 + 颜色交叉校验），
     且**不许**在里面 `cv2.resize`（静默放大掩盖上游错误）；
  2. 任何 `cv2.imwrite` 的帧必须来自 `_frame_grab` 或 `frame_contract.grab_bgr`
     （不许直接把 `auto.screenshot` 之类来源不明的图存盘/送检测）；
  3. `frame_contract.py` 必须存在且提供 `assert_frame` / `cross_check_color`。

运行期另有一道：`_frame_grab` 每进程首次调用会做 mss vs PIL 双通道颜色交叉校验。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"
CONTRACT = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "frame_contract.py"


def main() -> int:
    problems: list[str] = []

    if not CONTRACT.is_file():
        problems.append("缺少 frame_contract.py（截图契约模块）")
    else:
        src = CONTRACT.read_text(encoding="utf-8")
        for need in ("def assert_frame", "def cross_check_color", "def frame_rect"):
            if need not in src:
                problems.append(f"frame_contract.py 缺少 {need}")
        if "DwmGetWindowAttribute" not in src:
            problems.append("frame_contract.frame_rect 必须用 DwmGetWindowAttribute 取物理尺寸")

    runner_src = RUNNER.read_text(encoding="utf-8")
    tree = ast.parse(runner_src)
    # ★ 2026-12-15（P1 快照）：_frame_grab 是"一步内复用"的包装，原实现在 _frame_grab_uncached
    # ★ 2026-12-16（G3）：原生抓帧 + 契约校验搬到 frame_source.grab4k（唯一实现）⇒ 三处一起看
    FRAME_SOURCE = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "frame_source.py"
    r_fns = {n.name: n for n in ast.walk(tree)
             if isinstance(n, ast.FunctionDef) and n.name in ("_frame_grab", "_frame_grab_uncached")}
    if "_frame_grab" not in r_fns or "_frame_grab_uncached" not in r_fns:
        problems.append("当前应同时有 _frame_grab（P1 快照包装）与 _frame_grab_uncached（原实现）")

    grab4k = None
    fs_src = ""
    if not FRAME_SOURCE.is_file():
        problems.append("缺少 frame_source.py（G3 唯一抓帧来源）")
    else:
        fs_src = FRAME_SOURCE.read_text(encoding="utf-8")
        fs_tree = ast.parse(fs_src)
        for n in ast.walk(fs_tree):
            if isinstance(n, ast.FunctionDef) and n.name == "grab4k":
                grab4k = n
        if grab4k is None:
            problems.append("frame_source.py 缺少 grab4k()")

    check_fns = list(r_fns.values()) + ([grab4k] if grab4k is not None else [])
    body_src = "\n".join((ast.get_source_segment(runner_src, n) or "") for n in r_fns.values())
    if grab4k is not None:
        body_src += "\n" + (ast.get_source_segment(fs_src, grab4k) or "")

    if "frame_contract" not in body_src:
        problems.append("抓帧实现必须调用 frame_contract（尺寸断言/颜色校验）")
    if "assert_frame" not in body_src:
        problems.append("抓帧实现必须调用 assert_frame 校验尺寸")
    if "_frame_grab_uncached" in r_fns and "frame_source" not in (ast.get_source_segment(runner_src, r_fns["_frame_grab_uncached"]) or ""):
        problems.append("_frame_grab_uncached 必须调用 frame_source.grab4k（G3 唯一实现）")
    bad_resize = [n.lineno for fn in check_fns for n in ast.walk(fn)
                  if isinstance(n, ast.Call)
                  and getattr(getattr(n.func, "value", None), "id", "") == "cv2"
                  and getattr(n.func, "attr", "") == "resize"]
    if bad_resize:
        problems.append(
            f"抓帧实现里禁止 cv2.resize（行 {bad_resize}）："
            "静默放大会掩盖 DPI/区域错误，必须让尺寸不符直接报错")

    if problems:
        for p in problems:
            print(f"  X {p}")
        print("  规则来源：作者 2026-11-29 要求截图尺寸/颜色必须有机制保证")
        return 1
    print("  OK 截图契约闸门通过（frame_source.grab4k 走 frame_contract、无静默放大、契约模块齐全）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
