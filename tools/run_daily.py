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
import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _run_application_with_result(ctx, app_id: str, instance_idx: int) -> tuple[bool, str]:
    """跑一个应用并返回**真正的运行结果**（`OperationResult.success`）。

    为什么不用 `ctx.run_context.run_application()`：
        它的返回值是「有没有成功启动」，docstring 原话
        `Returns: bool: 是否成功启动运行（不关心运行结果）`。
        2026-12-11 的「168 秒假成功」就是被它坑的：
            指令[ 一条龙 ] 执行失败 返回状态 未识别到祝福   ← 连游戏都没进去
            === 一键长草结束：ok=True ===                  ← 却报成功

    这里复刻 `run_application()` 的上下文处理（设置 current_*、start_running/finally stop_running），
    只多拿一样东西：`op_result.success`。任何一步失败都返回 ``(False, 原因)``，不谎报成功。
    """
    from one_dragon.base.operation.application import application_const

    rc = ctx.run_context
    if not ctx.ready_for_application:
        return False, "上下文未就绪（ready_for_application=False）"
    if not rc.is_app_registered(app_id):
        return False, "应用 %s 未注册" % app_id
    app = rc.get_application(app_id, instance_idx, application_const.DEFAULT_GROUP_ID)
    if app is None:
        return False, "get_application 返回 None"

    if not rc.start_running():
        return False, "start_running 失败（上下文不在 STOP 态）"
    try:
        rc.current_app_id = app_id
        rc.current_instance_idx = instance_idx
        rc.current_group_id = application_const.DEFAULT_GROUP_ID
        rc.current_application = app
        op_result = app.execute()
    except Exception as exc:                                # noqa: BLE001
        return False, "执行异常 %s: %s" % (type(exc).__name__, exc)
    finally:
        try:
            rc.stop_running()
        except Exception:                                   # noqa: BLE001
            pass
        rc.current_app_id = None
        rc.current_instance_idx = None
        rc.current_group_id = None
        rc.current_application = None

    success = bool(getattr(op_result, "success", False))
    status = getattr(op_result, "status", "") or ""
    return success, ("success" if success else "OperationResult.success=False（status=%r）" % status)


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
    ap.add_argument("--app", default=None, help="只跑单个应用（等价 GUI 的「单个功能」按钮），如 sim_universe（差分宇宙）/ trailblaze_power（清体力）")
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
        # ★ 2026-12-10：`--app div_uni` 是我写错的帮助文本 —— 真实 id 是 `sim_universe`。
        #   非法 id 会让 run_application 直接失败且提示含糊，这里先校验并给候选。
        # ★ 目录名不可靠（application/div_uni 是**操作目录**，不是应用）⇒ 直接读每个 *_const.py 的 APP_ID
        import glob as _glob
        import re as _re

        _app_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'src', 'sr_od', 'application')
        valid = []
        for _p in _glob.glob(os.path.join(_app_dir, '*', '*_const.py')):
            try:
                _m = _re.search(r"^APP_ID\s*=\s*[\'\"]([^\'\"]+)[\'\"]",
                                io.open(_p, encoding='utf-8').read(), _re.M)
            except Exception:                           # noqa: BLE001
                continue
            if _m:
                valid.append(_m.group(1))
        valid = sorted(set(valid))
        if valid and args.app not in valid:
            print(f"  [错误] --app {args.app!r} 不是合法应用 id", flush=True)
            print(f"  可选：{valid}", flush=True)
            return 2
        print(f"  === 只执行单个应用：{args.app}（等价 GUI 单个功能按钮）===", flush=True)
        _app_id = args.app
    else:
        _app_id = application_const.ONE_DRAGON_APP_ID

    # ★★ 2026-12-14（事故复盘，默认关）：`run_application()` 的返回值是
    #   **「有没有成功启动」**，不是「跑成功没有」——它的 docstring 原话：
    #   `Returns: bool: 是否成功启动运行（不关心运行结果）`。
    #
    #   于是 2026-12-11 04:08 出现「168 秒假成功」：
    #       [ERROR] 指令[ 进入游戏 ] 执行失败 返回状态 未识别到祝福
    #       [ERROR] 指令[ 一条龙 ] 执行失败 返回状态 未识别到祝福
    #       === 一键长草结束：ok=True ===        ← 一条龙连游戏都没进去，却报成功
    #   外层只看退出码 ⇒ 那天记成 ✅（耗时 2.8 分钟）。
    #
    #   这里给出**真结果**的取法：自己建应用、`execute()` 拿 `OperationResult.success`。
    #   默认仍走旧路径（`OD_VERDICT_FROM_RESULT=1` 才启用），等每日流水验一轮再切默认。
    if os.environ.get("OD_VERDICT_FROM_RESULT", "0") == "1":
        ok, _detail = _run_application_with_result(ctx, _app_id, inst.idx)
        print(f"  === 一键长草（取真结果）：ok={ok} 原因={_detail} ===", flush=True)
    else:
        ok = ctx.run_context.run_application(
            _app_id, inst.idx, application_const.DEFAULT_GROUP_ID)
        print(f"  === 一键长草结束：ok={ok} ===", flush=True)

    # ★ 2026-12-29（作者 A）：「结束后」设置（config/one_dragon.yml 的 after_done）—— headless 也要执行。
    #   以前只有 GUI 的 OneDragonRunInterface（on_context_state_changed）与 SrOneDragonApp.__debug() 会
    #   执行；每日自动化走的这里（无头）没读它 ⇒ 选了「关闭游戏」也不关（12-29 早上游戏一直开到 07:30）。
    #   与 GUI 对齐：关闭游戏 → ctx.controller.close_game()；关机 → cmd_utils.shutdown_sys(60)。
    try:
        from one_dragon.base.config.one_dragon_config import AfterDoneOpEnum

        _after = ctx.one_dragon_config.after_done
        if _after == AfterDoneOpEnum.SHUTDOWN.value.value:
            from one_dragon.utils import cmd_utils

            cmd_utils.shutdown_sys(60)
        elif _after == AfterDoneOpEnum.CLOSE_GAME.value.value:
            ctx.controller.close_game()
    except Exception as _e:                                # noqa: BLE001
        print(f'  [警告] 结束后动作执行失败：{type(_e).__name__}: {_e}', flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
