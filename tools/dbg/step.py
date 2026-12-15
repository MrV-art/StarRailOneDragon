# -*- coding: utf-8 -*-
"""**单步调试的唯一入口**（作者 2026-12-11 要求）。

背景（2026-12-10 夜里的真实事故）：
    我为了"快点验证过门"，自己写脚本直接调 `runner._advance_stage_loop()`
    （那是主流程**第 ④ 步之后**才该用的子步骤），跳过了流程里的
    「战斗区优先开怪 → 门开了才找门」判据。
    结果：8/13 战斗区里怪没清、门没开，脚本却一直在找门 ⇒ 6 轮失败 → 转 30°
    → 12 轮 → 战术退出 → 再来一遍 → 100 多秒白耗。
    作者看到的现象是"为什么会找门，不该先打怪吗"，而我的日志在讲"门没检出" ——
    **两边说的不是同一件事**。这类错会直接破坏协作信任。

规矩（硬）：
    · 单步调试**只能**调 `runner.STEP_ENTRY()`（= `_flow_step_once_raw`）。
    · 不许直接调内部子步骤（`_advance_stage_loop` / `_battle_step` / `pick_station` …）
      来代替单步；要测子步骤，只能作为"排查实验"并明确说明"这不是单步"。
    · 每次单步必须报三样：**当前界面 → 它选的动作 → 返回结论**。

用法：
    python tools/dbg/step.py                 # 走一步
    python tools/dbg/step.py --repeat 3 --pause 2   # 连走 3 步，每步间隔 2 秒
    python tools/dbg/step.py --dry           # 只看会做什么，不执行
"""
from __future__ import annotations

import argparse
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)


def _runner():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def one_step(dry: bool = False) -> str:
    """走**一步**：界面 → 动作 → 结论（全部由流程自己决定）。"""
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    R = _runner()
    R._ensure_foreground()
    ui_before = F.detect_state()
    # ★ 2026-12-15（待办 5）：以前这里只打 `detect_state()`，而「结论」里打的是 `_screen_kind`
    #   （例如选择页：detect_state=in_run，_screen_kind=choice_page —— 判据不同、显示对不上）。
    #   现在两个都打，并且「界面=」跟「结论」用同一个判据（_screen_kind，动作真正按它分发）。
    kind_before = R._screen_kind()
    stage_before = R._stage_label()
    print(f"[单步] 界面={kind_before}（ui_flow={ui_before}）阶段={stage_before}", flush=True)
    if dry:
        return "(dry-run：不执行)"
    entry = getattr(R, "STEP_ENTRY", None)
    if entry is None:
        raise SystemExit("runner.STEP_ENTRY 不存在 —— 单步入口必须唯一，见 tools/dbg/step.py")
    t0 = time.time()
    conclusion = entry()
    dt = time.time() - t0
    ui_after = F.detect_state()
    kind_after = R._screen_kind()
    stage_after = R._stage_label()
    print(f"[单步] 结论={conclusion}｜{dt:.1f}s", flush=True)
    print(f"[单步] 之后：界面={kind_after}（ui_flow={ui_after}）阶段={stage_after}", flush=True)
    return conclusion or ""


def main() -> int:
    ap = argparse.ArgumentParser(description="差分宇宙单步调试（唯一入口）")
    ap.add_argument("--repeat", type=int, default=1, help="连走几步")
    ap.add_argument("--pause", type=float, default=2.0, help="步间间隔秒")
    ap.add_argument("--dry", action="store_true", help="只看界面，不执行")
    args = ap.parse_args()
    for i in range(max(1, args.repeat)):
        print(f"===== 第 {i + 1}/{args.repeat} 步 =====", flush=True)
        one_step(dry=args.dry)
        if i + 1 < args.repeat and not args.dry:
            time.sleep(max(0.0, args.pause))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
