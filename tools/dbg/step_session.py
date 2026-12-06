# -*- coding: utf-8 -*-
"""**常驻单步会话**：让状态卡一直显示「上一步的结果 + 等待下一步」。

为什么需要（作者 2026-11-30 实测）：
  `step_act.py` 是**一次性进程**，跑完就退出 ⇒ 心跳停 ⇒ 卡片 10 秒后自动变 `idle`、
  丙 变成「脚本未在跑」。作者看到的就是「怎么没显示啊」。

做法：
  常驻进程 + **命令文件**驱动：
    1. 保持心跳，卡片一直显示 `step_wait`（等待下一步）；
    2. 每 0.4 秒看一次 `debug/step_cmd.txt`，内容变了就执行**一条**命令；
    3. 执行完把结果写进卡片（甲/乙/丙），并把命令文件清空。

命令（往 debug/step_cmd.txt 里写一行即可）：
    observe                 只判定
    center                  只做一次居中
    walk 1.0                按 W 走 1.0 秒
    f 事件                   按一次 F（标签=事件，走白名单）
    esc                     按一次 ESC
    click:确认               点一次文字按钮（精确匹配）
    quit                    结束会话
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
CMD = ROOT / "debug" / "step_cmd.txt"
INFO = ROOT / "debug" / "step_session.json"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import dbg
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)

    mapping = getattr(R, "_NEXT_ACTION", {})
    CMD.parent.mkdir(parents=True, exist_ok=True)
    CMD.write_text("", encoding="utf-8")
    last = {"result": "等待第一步（往 debug/step_cmd.txt 写一条命令）"}

    def snap(tag: str) -> str:
        frame = R._frame_grab()
        kind = R._screen_kind(frame) if frame is not None else "unknown"
        stage = ""
        try:
            stage = R._stage_text() or ""
        except Exception:                        # noqa: BLE001
            pass
        titles = R._find_event_titles(bgr=frame) if frame is not None else []
        boxes = ET.find_event_boxes(frame) if frame is not None else []
        chosen = None
        if boxes:
            chosen = min(boxes, key=lambda b: abs((b[0][0] + b[1][0]) / 2 - 960))
        cx = int((chosen[0][0] + chosen[1][0]) / 2) if chosen else None
        seen = (f"阶段={stage or '无'} 标题牌={len(titles)} 画框={len(boxes)}"
                + (f" 选中 cx={cx}" if cx is not None else " 选中=无"))
        nxt = mapping.get(kind, "（未登记）")
        dbg.set_view(kind=kind, seen=seen, next_action=nxt)
        dbg.decide("step", phase=tag, result=last["result"])
        print(f"  甲 {kind} | 乙 {seen} | 丙 {nxt}", flush=True)
        return kind

    def _plan_once() -> str:
        """加载并调用 plan_step.plan_once()（tools 不是包 ⇒ 按文件路径加载）。"""
        try:
            import importlib.util as _ilu
            _ps = (ROOT / "tools" / "dbg" / "plan_step.py")
            _spec = _ilu.spec_from_file_location("plan_step", str(_ps))
            _mod = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(_mod)      # type: ignore[union-attr]
            return _mod.plan_once()
        except Exception as _e:                    # noqa: BLE001
            return f"预演失败：{type(_e).__name__}: {_e}"

    def run_cmd(cmd: str) -> None:
        cmd = cmd.strip()
        print(f"  >>> 执行命令: {cmd}", flush=True)
        # ★ 2026-12-01（作者要求）：`flow 3` / `flow3` 连跑 N 步，**每步各打一行甲乙丙**。
        #   上限 FLOW_BATCH_MAX=5：每步约 5~8 秒，5 步 ≈ 40 秒，仍在 60~90 秒预算内。
        _m = None
        if cmd.startswith("flow"):
            import re as _re
            _m = _re.fullmatch(r"flow\s*(\d*)", cmd)

        if cmd == "flow" or (_m and _m.group(1)):
            # ★ 2026-11-30 作者要求：**自动化自己走一步** —— 用 runner 自己的决策，
            #   不是我在外面写死动作。卡片先写"它自己的判断"，再执行一个动作，再重判。
            _n = int(_m.group(1)) if (_m and _m.group(1)) else 1
            _n = max(1, min(5, _n))          # 上限 5（作者：一批别太长）
            if _n > 1:
                print(f"  >>> 连跑 {_n} 步（每步一行甲/乙/丙）", flush=True)
            step = ""
            for _i in range(_n):
                if _n > 1:
                    print(f"  ---------- 第 {_i + 1}/{_n} 步 ----------", flush=True)
                step = R.flow_step_once()
                # ★ 每步**立刻打印**（原来只在循环后打一次 ⇒ 连跑只看到最后一步）
                print(f"  >>> 自动化单步：{step}", flush=True)
            # ★ 2026-12-01（作者要求）：连跑 N 步后，**自动报「第 N+1 步的意图」**
            #   （只读预演，不动作）——这样一批跑完就知道下一步会干什么。
            _nxt = _plan_once()
            print(f"  >>> 第 {_n + 1} 步意图（预演，未执行）：{_nxt}", flush=True)
            last["result"] = step
            snap("flow")
            # snap() 会用状态映射覆盖"丙 作"，这里再写回**自动化自己的判断**
            dbg.set_view(kind=dbg._VIEW.get("kind") or "in_run",
                         seen=dbg._VIEW.get("seen") or "",
                         next_action=f"[自动单步] {step}")
            dbg.decide("flow", phase="one_step")
        elif cmd == "plan":
            # ★ 2026-12-01（作者要求）：**预演**——只判断不动作，先告诉你"下一步会做什么"
            _p = _plan_once()
            print(f"  >>> 预演：{_p}", flush=True)
            last["result"] = _p
            snap("plan")
        elif cmd == "observe":
            last["result"] = "已判定（未动作）"
            snap("observe")
        elif cmd == "center":
            boxes = ET.find_event_boxes(R._frame_grab())
            if not boxes:
                last["result"] = "没有画框 ⇒ 未居中"
            else:
                ok = R._rotate_feature_to_center(
                    lambda: (ET.find_event_boxes(R._frame_grab()) or [None])[0],
                    tol_ratio=0.015, max_iters=2, iter_cap=2, label="单步居中")
                last["result"] = f"居中结果={ok}"
            snap("center")
        elif cmd.startswith("walk"):
            parts = cmd.split()
            secs = float(parts[1]) if len(parts) > 1 else 0.6
            R._send_key_raw("w", up=False)
            time.sleep(max(0.1, secs))
            R._send_key_raw("w", up=True)
            last["result"] = f"走了 {secs:.1f}s 并松开 W"
            snap("walk")
        elif cmd.startswith("f"):
            parts = cmd.split(maxsplit=1)
            lab = parts[1].strip() if len(parts) > 1 else None
            ok = R._press_f_series(key0=None, label_hint=lab)
            last["result"] = f"按 F 结果={ok}（label_hint={lab!r}）"
            snap("f")
        elif cmd == "esc":
            R._send_key_raw("esc", up=False)
            time.sleep(0.05)
            R._send_key_raw("esc", up=True)
            last["result"] = "已发 ESC"
            snap("esc")
        elif cmd.startswith("click:"):
            text = cmd.split(":", 1)[1].strip()
            ok = R._click_reset_button(text, (0.0, 0.0, 1.0, 1.0))
            last["result"] = f"点「{text}」结果={ok}"
            snap("click")
        else:
            last["result"] = f"未知命令 {cmd!r}"
            print(f"  ! {last['result']}", flush=True)

    print("  常驻单步会话已启动：往 debug/step_cmd.txt 写命令（quit 结束）", flush=True)
    try:
        # 先做一次判定，让卡片立刻有内容
        last["result"] = "会话启动"
        snap("start")
        while True:
            raw = ""
            try:
                raw = CMD.read_text(encoding="utf-8").strip() if CMD.is_file() else ""
            except Exception:                    # noqa: BLE001
                raw = ""
            if raw:
                CMD.write_text("", encoding="utf-8")
                if raw == "quit":
                    break
                try:
                    run_cmd(raw)
                except Exception as exc:         # noqa: BLE001
                    last["result"] = f"命令异常 {type(exc).__name__}: {exc}"
                    print(f"  ! {last['result']}", flush=True)
                INFO.write_text(f'{{"cmd": "{raw}"}}', encoding="utf-8")
            else:
                # 保持心跳：每 2 秒用"等待下一步"刷一次卡（不让它变 idle）
                dbg.set_view(kind=dbg._VIEW.get("kind") or "step_wait",
                             seen=dbg._VIEW.get("seen") or "",
                             next_action=f"等待下一步（{last['result']}）")
                dbg.decide("step_wait", phase="idle_wait")
                time.sleep(2.0)
                continue
            time.sleep(0.4)
    except KeyboardInterrupt:
        print("  会话被中断")
    finally:
        try:
            R._send_key_raw("w", up=True)
        except Exception:                        # noqa: BLE001
            pass
        dbg.set_view(kind="idle", seen="单步会话已结束", next_action="—")
        dbg.decide("step", phase="quit")
        bridge.uninstall_bridge()
    print("  单步会话结束", flush=True)
    return 0


def _entry_guard() -> None:
    """入口自检（2026-12-06 作者要求）：改完工具代码直接跑也要过静态闸。

    --no-guard 可救急跳过；提交与 CI 仍会拦。
    """
    if "--no-guard" in sys.argv:
        print("  ⚠ 已跳过入口静态闸（--no-guard）")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from dev.guard_changed import require_clean
    require_clean()


if __name__ == "__main__":
    _entry_guard()
    sys.exit(main())
