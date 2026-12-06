# -*- coding: utf-8 -*-
"""无头跑「一键长草（每日）」—— 用项目自己的 SrOneDragonApp。

为什么需要这个脚本（2026-12-02）：
    `src/sr_od/application/one_dragon_app/sr_one_dragon_app.py` 里的 `__debug()` 已过时
    （调 `ctx.async_init_ocr()`，而现在的 SrContext 只有 `init_ocr` / `init_async`）⇒ 直接跑会
    `AttributeError`。这个小脚本用**当前 API**（`init_by_config()` + `init_ocr()`）复现同样的动作：
        打开并进入游戏 → 按 `config/01/one_dragon_app.yml` 的 `app_run_list` 依次跑。

用法：
    .venv\\Scripts\\python.exe tools/run_daily.py            # 正常跑
    .venv\\Scripts\\python.exe tools/run_daily.py --dry-run   # 只打印将要跑哪些 app
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                  # noqa: BLE001
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不真正执行")
    ap.add_argument("--no-guard", action="store_true",
                    help="跳过入口静态闸（救急用；提交与 CI 仍会拦）")
    ap.add_argument("--app", default=None, help="只跑单个应用（等价 GUI 的「单个功能」按钮），如 div_uni / trailblaze_power")
    args = ap.parse_args()

    # ★ 入口自检（2026-12-06 作者要求）：改完代码直接跑也必须过静态闸，
    #   否则「绕开提交直接跑」就是一条没人管的路。--no-guard 可救急跳过。
    if not args.no_guard:
        sys.path.insert(0, str(ROOT / 'tools'))
        from dev.guard_changed import require_clean
        require_clean()

    from sr_od.context.sr_context import SrContext

    ctx = SrContext()
    ctx.init_by_config()
    try:
        ctx.init_ocr()
    except Exception as exc:                               # noqa: BLE001
        print(f"  [警告] init_ocr 失败（继续，部分 app 可能不可用）：{type(exc).__name__}: {exc}")

    # ★ `OneDragonConfig.__init__()` 只收 self（配置由 ctx 持有）⇒ 直接用 ctx 里的实例
    cfg = ctx.one_dragon_config
    inst = cfg.current_active_instance
    idx = inst.idx
    print(f"  当前实例={idx} 名称={inst.name!r}", flush=True)
    from one_dragon.base.config.one_dragon_app_config import OneDragonAppConfig
    app_cfg = OneDragonAppConfig(idx)
    run_list = app_cfg.app_run_list
    print(f"  本次将依次执行 {len(run_list)} 个应用：{run_list}", flush=True)

    if args.dry_run:
        print("  --dry-run：到此为止", flush=True)
        return 0

    # ★ 2026-12-07（作者要求）：一条龙启动前先处理「人在差分宇宙里」的情况
    #   → 暂离回大世界（**不结算**）；见 docs/状态机.md §3.4 EXIT 表。
    try:
        from du_leave import leave_if_in_div_uni
        if not leave_if_in_div_uni(ctx):
            print('  [警告] 差分宇宙暂离失败 → 继续尝试跑一条龙', flush=True)
    except Exception as _exc:                       # noqa: BLE001
        print(f'  [警告] 差分宇宙暂离检查异常：{type(_exc).__name__}: {_exc}', flush=True)

    # ★ 必须走 `run_context.run_application()`：它内部会 `start_running()`（初始化控制器），
    #   直接 `app.execute()` 会因为上下文仍在 STOP 而被判「人工结束」（实测 operation.py:677）。
    from one_dragon.base.operation.application import application_const
    inst = cfg.current_active_instance
    print("  === 开始执行一键长草（run_context.run_application）===", flush=True)
    if args.app:
        print(f"  === 只执行单个应用：{args.app}（等价 GUI 单个功能按钮）===", flush=True)
        ok = ctx.run_context.run_application(
            args.app, inst.idx, application_const.DEFAULT_GROUP_ID)
    else:
        ok = ctx.run_context.run_application(
            application_const.ONE_DRAGON_APP_ID, inst.idx, application_const.DEFAULT_GROUP_ID)
    print(f"  === 一键长草结束：ok={ok} ===", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
