"""M2 实机验证：跑一局差分宇宙，**带预期**观察状态机与决策链。

两种模式
--------
1. **跑满时长**（老行为，不带 `--expect-*`）::

       python tools\\dbg\\m2_live.py --minutes 12

2. **单假设验证（推荐）** —— 带预期，**达成即成功退出 / 超时立即中止并留证据**::

       python tools\\dbg\\m2_live.py --expect-stage "2/13" --expect-within 90

   ★ 2026-11-26 21:5x 新增（作者要求"迭代要快、别跑满 12 分钟才发现注定失败"）：
     之前一轮 12 分钟，明明第 90 秒就看出"环视没门"，还要等扫场 100 秒跑完。
     现在：主循环跑在后台线程，主线程每秒看一次阶段行；
       * 预期达成 ⇒ 立刻收尾，退出码 0；
       * 超时未达成 ⇒ **立刻中止**，把「最后帧 + 阶段 + 决策统计 + 失败类型」写进
         ``debug/failures/<时间>-<名字>/``，退出码 2。

流程
----
1. 接管游戏窗口 → attach M0 session（帧库 + 事件，默认 1 fps）；
2. 若不在差分宇宙局内则进局；
3. 装上移植版四个处理器，跑 ``runner._our_loop``（状态机驱动版）；
4. 收尾（**任何路径都走**）：释放按键（复用 ``release_keys.main``）、断开桥接、收 session、
   生成回放页、写失败快照/汇总。

注意
----
* 只在 DeepSeek API 谷段跑（峰段：周一至周五 09:00–12:00、14:00–18:00）；
* 全程用 CaptureGate 单点截图（M0 保证），非并发截图；
* 按 F 走低频单次 + 稳定确认 + 冷却（作者要求，勿改）；
* **中止时会强杀进程**（``os._exit``）：所以必须**先**释放按键再退出，
  否则游戏层面按键卡住（作者 2026-11-15 抓过两次）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import types
from pathlib import Path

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

FAIL_ROOT = PROJECT / "debug" / "failures"


def _start_focus_keeper(interval: float = 15.0):
    """前台保活线程：每 interval 秒确认游戏窗口是前台，不是就拉回来。

    ★ 2026-11-25 20:0x：实机跑的时候角色"原地不动、镜头不转"（画面差恒 ~1.0），
      而单独探针里同样的 _walk / _turn_camera 差分是 10~18 ⇒ 差别就在**前台**。
      后台 python 进程不会抢焦点，但别的窗口（终端/IDE）可能抢走游戏焦点。
    """
    import win32gui

    state = {"hwnd": None, "fixes": 0, "stop": False}

    def loop():
        while not state.get("stop"):
            time.sleep(interval)
            try:
                hs = []
                win32gui.EnumWindows(
                    lambda h, _: hs.append(h) if (win32gui.IsWindowVisible(h)
                                                  and "星穹铁道" in win32gui.GetWindowText(h)) else None,
                    None)
                if not hs:
                    continue
                state["hwnd"] = hs[0]
                if win32gui.GetForegroundWindow() != hs[0]:
                    win32gui.SetForegroundWindow(hs[0])
                    state["fixes"] += 1
            except Exception:                # noqa: BLE001
                pass

    th = threading.Thread(target=loop, daemon=True)
    th.start()
    return state


def _read_counts(session_dir: Path | None) -> dict:
    """回读 session：卡住诊断、状态转移、以及**按 gate 统计的决策条数**。"""
    out = {"stuck": 0, "transitions": 0, "decisions": {}, "press_f_outcomes": {}}
    if not session_dir:
        return out
    ev = Path(session_dir) / "events.jsonl"
    if not ev.is_file():
        return out
    for line in ev.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except Exception:                    # noqa: BLE001
            continue
        kind = e.get("kind")
        data = e.get("data") or {}
        if kind == "detect" and data.get("name") == "stuck":
            out["stuck"] += 1
        elif kind == "state":
            out["transitions"] += 1
        elif kind == "decision":
            gate = data.get("gate", "?")
            out["decisions"][gate] = out["decisions"].get(gate, 0) + 1
            if gate == "press_f" and data.get("outcome"):
                oc = data["outcome"]
                out["press_f_outcomes"][oc] = out["press_f_outcomes"].get(oc, 0) + 1
    return out


def _recent_decisions(session_dir: Path | None, limit: int = 15) -> list[dict]:
    """最近 N 条决策（写进失败快照，排查时不用再翻 events.jsonl）。"""
    out: list[dict] = []
    if not session_dir:
        return out
    ev = Path(session_dir) / "events.jsonl"
    if not ev.is_file():
        return out
    for line in ev.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except Exception:                    # noqa: BLE001
            continue
        if e.get("kind") == "decision":
            data = dict(e.get("data") or {})
            data["rel"] = e.get("rel")
            out.append(data)
    return out[-limit:]


def _guess_fail_type(stage: str, expect: str, counts: dict) -> str:
    """根据"预期没达成"和决策统计，给这次失败归一个类型（便于按类聚合）。"""
    if counts["decisions"].get("find_door", 0):
        return "DOOR_NOT_FOUND"          # 找了门但没找到/没进去
    if counts["decisions"].get("gate", 0):
        return "PANEL_GATE_STUCK"        # 卡在选择界面/事件页
    if counts.get("stuck", 0):
        return "STUCK_DIAGNOSED"
    if not stage:
        return "NO_STAGE_TEXT"
    return "STAGE_NOT_ADVANCED"


def _hard_release_and_detach(keeper, sess, bridge) -> dict:
    """收尾：停保活 → 释放按键（复用 release_keys 工具）→ 断开桥接 → 收 session。"""
    info = {}
    try:
        if keeper is not None:
            keeper["stop"] = True
    except Exception:                        # noqa: BLE001
        pass
    try:
        b = bridge.current_input()
        if b is not None:
            b.release_all_keys("m2_live 收尾")
    except Exception:                        # noqa: BLE001
        pass
    try:
        import release_keys

        rc = release_keys.main()
        info["release_rc"] = rc
    except Exception as exc:                 # noqa: BLE001
        info["release_rc"] = f"ERR {type(exc).__name__}: {exc}"
    try:
        bridge.uninstall_bridge()
    except Exception:                        # noqa: BLE001
        pass
    try:
        info["session"] = dbg.detach() if sess else None
    except Exception as exc:                 # noqa: BLE001
        info["session"] = {"error": f"{type(exc).__name__}: {exc}"}
    return info


def _write_failure(dir_path: Path, payload: dict, ctl, session_dir: Path | None) -> str | None:
    """写失败快照：summary.json + 最后录到的帧 + 当前实时帧。"""
    dir_path.mkdir(parents=True, exist_ok=True)
    last_frame = None
    if session_dir:
        frames = sorted((Path(session_dir) / "frames").glob("*.jpg"))
        if frames:
            last_frame = frames[-1]
    if last_frame:
        try:
            (dir_path / "last_recorded.jpg").write_bytes(last_frame.read_bytes())
            payload["last_frame"] = "last_recorded.jpg"
        except Exception:                    # noqa: BLE001
            pass
    if ctl is not None:
        try:
            import cv2

            rgb = ctl.get_screenshot()
            if rgb is not None:
                import numpy as np

                bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
                cv2.imwrite(str(dir_path / "at_abort.png"), bgr)
                payload["at_abort"] = "at_abort.png"
        except Exception:                    # noqa: BLE001
            pass
    (dir_path / "summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(dir_path / "summary.json")


LOCK_PATH = Path(__file__).resolve().parents[2] / "debug" / "m2_live.lock"


def single_instance() -> bool:
    """**单实例锁**：两个 m2_live 同时跑 = 一个按 ESC 另一个也在按 = 作者看到的"疯狂按 ESC"。

    返回 True = 拿到锁，可以继续；False = 已有实例在跑，直接退出。
    """
    import os

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOCK_PATH.exists():
            old = int(LOCK_PATH.read_text(encoding="utf-8").strip() or "0")
            if old > 0:
                try:
                    os.kill(old, 0)          # 还活着
                    print(f"  ✗ 已有 m2_live 实例在运行（pid={old}）⇒ 本次不启动")
                    return False
                except OSError:
                    pass                     # 僵尸锁，继续接管
        LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
        import atexit

        atexit.register(lambda: LOCK_PATH.unlink(missing_ok=True))
        return True
    except Exception as exc:                 # noqa: BLE001
        print(f"  ! 单实例锁异常（继续运行）：{exc}")
        return True


def main() -> int:
    if not single_instance():
        return 2
    ap = argparse.ArgumentParser(description="M2 实机验证（带预期 / 早停 / 失败快照）")
    ap.add_argument("--minutes", type=float, default=12.0, help="主循环预算（分钟）")
    ap.add_argument("--fps", type=float, default=1.0, help="录制帧率")
    ap.add_argument("--name", default="m2live", help="session 名字后缀")
    ap.add_argument("--no-session", action="store_true", help="不录帧")
    ap.add_argument("--expect-stage", default="",
                    help="预期阶段行包含该子串（如 2/13）；给了就进入单假设模式")
    ap.add_argument("--expect-within", type=float, default=120.0,
                    help="预期必须在多少秒内达成（默认 120）")
    ap.add_argument("--expect-name", default="", help="这次假设的名字（写进失败归集）")
    ap.add_argument("--entry-timeout", type=float, default=180.0,
                    help="进局（含导航到差分宇宙）的超时秒数；超时立即中止并留证")
    args = ap.parse_args()

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import entry, runner
    from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("✗ 找不到游戏窗口（先启动游戏）")
        return 2

    sess = None
    keeper = None            # ★ 超时/异常清理路径会用，必须先绑定（原来 UnboundLocalError）
    if not args.no_session:
        sess = dbg.attach(ctl, name=args.name, fps=args.fps, note="M2 实机验证")
        print(f"  录像 session：{sess.dir}")

    bridge.install_bridge(ctl)
    entry.install_entry_hook()
    print(f"  起始：界面={screen.current_screen(refresh=True)!r} 局内={screen.is_in_run()}")
    if not screen.is_in_run():
        print(f"  不在局内 ⇒ 进局…（最多等 {args.entry_timeout:.0f}s）", flush=True)
        # ★ 2026-11-27 01:0x 事故：游戏重开落进了**普通战斗**（万色返空 boss），
        #   ensure_ready 一直卡着 ⇒ 预期监控根本没启动，录了 768 帧没有一条状态事件。
        #   现在把进局放子线程 + 主线程计时，超时就中止并留证（fail_type=ENTRY_TIMEOUT）。
        ready = {"ok": None, "done": False, "err": None}

        def _enter():
            try:
                ready["ok"] = bool(runner.ensure_ready(ctl, enter_run=True))
            except Exception as exc:         # noqa: BLE001
                ready["err"] = f"{type(exc).__name__}: {exc}"
            finally:
                ready["done"] = True

        eth = threading.Thread(target=_enter, name="m2-enter", daemon=True)
        eth.start()
        t_enter = time.monotonic()
        while not ready["done"]:
            if time.monotonic() - t_enter > args.entry_timeout:
                print(f"  ✗ 进局超时（{args.entry_timeout:.0f}s）⇒ 中止")
                info = _hard_release_and_detach(keeper, sess, bridge)
                sdir = (info.get("session") or {}).get("dir")
                payload = {
                    "verdict": "ENTRY_TIMEOUT",
                    "fail_type": "ENTRY_TIMEOUT",
                    "expect": args.expect_stage,
                    "expect_within_s": args.expect_within,
                    "expect_name": args.expect_name or "entry",
                    "elapsed_s": round(time.monotonic() - t_enter, 1),
                    "screen": str(screen.current_screen(refresh=True)),
                    "in_run": bool(screen.is_in_run()),
                    "stage": runner._stage_text() or "",
                    "session": sdir,
                    "note": "进局编排卡住：多半是游戏停在普通战斗/公告/登录界面，不在差分宇宙",
                }
                path = _write_failure(
                    FAIL_ROOT / f"{time.strftime('%Y%m%d-%H%M%S')}-ENTRY_TIMEOUT",
                    payload, ctl, Path(sdir) if sdir else None)
                print(f"  失败快照：{path}")
                sys.stdout.flush()
                os._exit(2)
            time.sleep(1.0)
        if not ready["ok"]:
            print(f"  ✗ 未能进局（err={ready['err']!r}）")
            _hard_release_and_detach(keeper, sess, bridge)
            return 1
    print(f"  进局：阶段={runner._stage_text()!r}")
    keeper = _start_focus_keeper(15.0)
    print("  前台保活已启动（每 15 秒确认游戏在前台）")

    du = DivergentUniverse()
    du.process_re_enter = types.MethodType(runner._our_re_enter, du)
    du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
    du.process_battle_stage_finish = types.MethodType(runner._our_stage_finish, du)
    du.process_event_stage = types.MethodType(runner._our_event_stage, du)

    # ---------- 单假设模式：预期 + 早停 + 失败快照 ----------
    if args.expect_stage:
        stage0 = runner._stage_text() or ""
        target = args.expect_stage
        if target in stage0:
            print(f"  ⚠ 起始阶段已是 {stage0!r}（含预期 {target!r}）⇒ 这条预期无意义，换个更靠后的阶段")
            _hard_release_and_detach(keeper, sess, bridge)
            return 3

        holder = {"stage": stage0, "done": False}
        t0 = time.monotonic()
        tag = args.expect_name or target.replace("/", "_")

        def _worker():
            try:
                holder["ok"] = runner._our_loop(du, max_minutes=args.minutes)
            except Exception as exc:         # noqa: BLE001
                holder["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                holder["done"] = True

        th = threading.Thread(target=_worker, name="m2-loop", daemon=True)
        th.start()
        print(f"  预期 [{tag}]：{args.expect_within:.0f} 秒内阶段行应出现 {target!r}", flush=True)

        verdict, code = None, 0
        hits = 0
        while True:
            stage_now = runner._stage_text() or ""
            if stage_now:
                holder["stage"] = stage_now
            # ★ 2026-11-26 22:1x 实机：OCR 会把 "(1/13)" 误读成 "2/3" / "3/3"，
            #   单次命中可能误判"预期达成" ⇒ 要求**连续 2 次**（≥1 秒）都命中才算。
            if target in stage_now:
                hits += 1
                if hits >= 2:
                    verdict, code = "EXPECT_MET", 0
                    break
            else:
                hits = 0
            if holder.get("error"):
                verdict, code = "LOOP_ERROR", 4
                break
            if time.monotonic() - t0 > args.expect_within:
                verdict, code = "EXPECT_TIMEOUT", 2
                break
            if holder["done"] and not holder.get("ok"):
                # 主循环自己退出了（预算到/结束），而预期没达成
                verdict, code = "LOOP_EXITED", 2
                break
            # 每 10 秒报一次进度，方便边跑边看
            el = time.monotonic() - t0
            if int(el) % 10 == 0:
                print(f"    [{el:5.0f}s] 阶段={stage_now!r}", flush=True)
                time.sleep(1.0)
            time.sleep(0.5)

        elapsed = time.monotonic() - t0
        info = _hard_release_and_detach(keeper, sess, bridge)
        sdir = (info.get("session") or {}).get("dir")
        counts = _read_counts(Path(sdir) if sdir else None)
        payload = {
            "verdict": verdict,
            "expect": target,
            "expect_within_s": args.expect_within,
            "expect_name": tag,
            "started_stage": stage0,
            "final_stage": runner._stage_text() or "",
            "elapsed_s": round(elapsed, 1),
            "loop_ok": holder.get("ok"),
            "loop_error": holder.get("error"),
            "counts": counts,
            "recent_decisions": _recent_decisions(Path(sdir) if sdir else None, 15),
            "session": sdir,
            "fail_type": None if code == 0 else _guess_fail_type(
                runner._stage_text() or "", target, counts),
        }
        print(f"\n  判定：{verdict}  用时 {elapsed:.0f}s  最终阶段={payload['final_stage']!r}")
        print(f"  决策统计：{counts['decisions']}")
        print(f"  press_f 结果分布：{counts['press_f_outcomes']}")
        print(f"  释放按键：{info.get('release_rc')}   session：{sdir}")
        if code != 0:
            path = _write_failure(FAIL_ROOT / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}", payload, ctl, Path(sdir) if sdir else None)
            print(f"  ✗ 失败类型：{payload['fail_type']}")
            print(f"  失败快照：{path}")
            # ★ 自动入档：把中止瞬间那帧存成**待审** fixture（不污染权威回归集）
            try:
                import fixture_from_failure

                fd = Path(path).parent
                pending = fixture_from_failure.capture(
                    fd / "at_abort.png" if (fd / "at_abort.png").is_file()
                    else (fd / "last_recorded.jpg"),
                    tag=f"{tag}_{payload['fail_type']}",
                    note=f"自动采集：{payload['verdict']} {payload['fail_type']} "
                         f"final_stage={payload['final_stage']!r}",
                    source=str(fd))
                if pending is not None:
                    payload["pending_fixture"] = str(pending)
            except Exception as exc:             # noqa: BLE001
                print(f"  ⚠ 自动入档失败（不影响判定）：{type(exc).__name__}: {exc}")
        else:
            print("  ✓ 预期达成（早停退出）")
        sys.stdout.flush()
        # 主循环线程是 daemon，直接用 os._exit 保证立刻停（按键已释放）
        os._exit(code)

    # ---------- 老模式：跑满时长 ----------
    ok = False
    try:
        ok = runner._our_loop(du, max_minutes=args.minutes)
    finally:
        info = _hard_release_and_detach(keeper, sess, bridge)

    print(f"  主循环结果：{ok!r}  最终阶段={runner._stage_text()!r}")
    sdir = (info.get("session") or {}).get("dir")
    if sdir:
        counts = _read_counts(Path(sdir))
        print(f"  session：帧 {(info.get('session') or {}).get('frames')}"
              f"  事件 {(info.get('session') or {}).get('events')}"
              f"  状态转移 {counts['transitions']}  **卡住诊断 {counts['stuck']}**")
        print(f"  回放页：{(info.get('session') or {}).get('replay')}")
        print(f"  决策统计：{counts['decisions']}")
        if counts["stuck"] == 0:
            print("  提示：本局没有触发卡住诊断（可能是顺利推进，或预算内没到时限）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
