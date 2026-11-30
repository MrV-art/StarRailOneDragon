# -*- coding: utf-8 -*-
"""L7：**找门兜底预算检查**（保护意图 I7）。

意图（作者原话）：「不管是旋转 2 圈扫描，还是居中扫描，在找不到的时候都重置位置」。
作者拍板：重置 1 次 / SEARCH 2 圈 / 居中不收敛也算找不到 / 步长 9°×80 步 / 重置后无门 ⇒ BLOCKED。

r99 的教训：一圈没有之后还去「逐扇排除候选门 → 盲走 → 扫场」，131 秒白烧，最后还没重置。
所以本闸门静态锁死：

  R1  `_exit_door_strict` 体内**不许**调用 `_long_sweep` / `_try_exit_candidates`
      / `_exit_by_walk_and_reenter` / `_blind_walk_and_poll_f`（一次都不行）；
  R2  体内必须**同时**出现 `_reset_position_closed` 与 `"BLOCKED"`（有重置、有终态）；
  R3  重置次数必须被限制为 1：出现 `_resets < 1` 之类的常量比较（防止有人改成 3 次/无限次）；
  R4  SEARCH 必须是 9°/步 × 80 步（2 圈）：常量里能查到时校验，防止被悄悄改回小步长空转。
"""

from __future__ import annotations

import re as _re

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"

FORBIDDEN = {"_long_sweep", "_try_exit_candidates", "_exit_by_walk_and_reenter",
             "_blind_walk_and_poll_f"}
FUNC = "_exit_door_strict"


def _check_event_area() -> list[str]:
    """R5：事件区/奖励区必须交给统一过门链，不许自己扫场/盲走/逐扇排除。"""
    import re as _re

    p = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py")
    src = p.read_text(encoding="utf-8")
    m = _re.search(r"(?ms)^def _our_event_stage\(.*?(?=^def )", src)
    out: list[str] = []
    if not m:
        return ["找不到 _our_event_stage（事件区 handler）"]
    body = m.group(0)
    for bad in FORBIDDEN:
        if bad + "(" in body:
            out.append(f"事件区 handler 里仍调用 {bad}()（I7 要求统一走 _exit_door_strict）")
    if "_exit_door_strict(" not in body:
        out.append("事件区 handler 没有调用 _exit_door_strict()（I7 要求统一入口）")
    return out


def _check_truthiness() -> list[str]:
    """R6：`_exit_door_strict()` 返回的是**字符串终态**，不许直接当真值用。

    由来：它返回 "EXIT_PASSED"/"ENEMY_SEEN"/"BLOCKED"，而 `if _exit_door_strict():`
    对 "BLOCKED" 也是真 ⇒ 把"失败上报"当成"成功过区"（2026-11-29 自查发现两处）。
    """
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    out: list[str] = []
    for i, ln in enumerate(src.splitlines(), 1):
        t = ln.strip()
        if t.startswith("if _exit_door_strict():") or t.startswith("return _exit_door_strict()"):
            out.append(f"runner.py:{i} 把 _exit_door_strict() 当真值用（应比较 == \"EXIT_PASSED\"）")
    return out


def _check_event_enum() -> list[str]:
    """R7：事件枚举/互动必须符合 I11 规格（作者 2026-11-29 定稿）。

    · 事件区必须调用 `_enumerate_events()`（完整枚举，不许退回单帧 3 轮循环）；
    · `_interact_event` 必须有"回到区域"完成判据（`_back_to_area`）；
    · 对话/枚举必须有上限（`_EV_DIALOG_STEPS` / `_EV_PROBE_MAX`），不许 while True；
    · 枚举只许 FINE 微调补帧，不许 SEARCH 转大圈 / 扫场。
    """
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    out: list[str] = []
    ev = _re.search(r"(?ms)^def _our_event_stage\(.*?(?=^def )", src)
    if not ev:
        return ["找不到 _our_event_stage"]
    body = ev.group(0)
    if "_enumerate_events(" not in body:
        out.append("事件区没有调用 _enumerate_events()（I11 要求完整枚举）")
    for banned in FORBIDDEN:
        if banned + "(" in body:
            out.append(f"事件区仍调用 {banned}()（I11 要求统一过门链）")
    it = _re.search(r"(?ms)^def _interact_event\(.*?(?=^def )", src)
    if not it:
        out.append("找不到 _interact_event()")
    else:
        ib = it.group(0)
        if "_back_to_area(" not in ib:
            out.append("_interact_event 没有『回到区域』判据 _back_to_area()")
        if "_EV_DIALOG_STEPS" not in ib and "_EV_DIALOG_SECONDS" not in ib:
            out.append("_interact_event 没有对话步数/时间上限")
        if "while True" in ib:
            out.append("_interact_event 里出现 while True（禁止开放式循环）")
    en = _re.search(r"(?ms)^def _enumerate_events\(.*?(?=^def )", src)
    if en:
        eb = en.group(0)
        if "_EV_PROBE_MAX" not in eb:
            out.append("_enumerate_events 没有补帧上限 _EV_PROBE_MAX")
        if '"search"' in eb:
            out.append("_enumerate_events 用了 SEARCH（枚举只许 FINE 微调）")
    return out


def main() -> int:
    tree = ast.parse(TARGET.read_text(encoding="utf-8"))
    src = TARGET.read_text(encoding="utf-8")
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == FUNC), None)
    if fn is None:
        print(f"  X 找不到函数 {FUNC}（改名了？闸门需要同步更新）")
        return 1
    body_src = ast.get_source_segment(src, fn) or ""
    bad: list[str] = []
    bad.extend(_check_event_area())
    bad.extend(_check_truthiness())
    bad.extend(_check_event_enum())

    # R1 禁止的兜底
    for name in sorted(FORBIDDEN):
        if re.search(rf"\b{name}\s*\(", body_src):
            bad.append(f"{FUNC} 里调用了禁止的兜底 {name}()（I7：一圈没有就重置，不许扫场/盲走）")

    # R2 必须既有重置又有 BLOCKED 终态
    if "_reset_position_closed(" not in body_src:
        bad.append(f"{FUNC} 里没有 _reset_position_closed（I7 要求找不到就重置）")
    if "BLOCKED" not in body_src:
        bad.append(f"{FUNC} 里没有 BLOCKED 终态（重置后仍无门必须停下来报 blocked）")

    # R3 重置上限必须是 1
    m = re.search(r"_resets\s*<\s*(\d+)", body_src)
    if not m:
        bad.append(f"{FUNC} 里找不到 '_resets < N' 的重置上限（防止无限重置）")
    elif int(m.group(1)) != 1:
        bad.append(f"{FUNC} 的重置上限是 {m.group(1)}，作者只批准 1 次")

    # R4 SEARCH 步长/步数
    # ★ 2026-11-30（作者裁定 B）：搜索参数已收口到 move_policy.TURN_PARAMS，
    #   本闸门改从那里读（不再要求函数里出现字面量常量）。
    prm = {}
    try:
        import importlib.util as _iu

        _spec = _iu.spec_from_file_location(
            "_mp", r"D:\_GAME_miHoYo_StarRail_OneDragon\src\sr_od\app\div_uni\m7a_port\move_policy.py")
        _mp = _iu.module_from_spec(_spec)
        _spec.loader.exec_module(_mp)
        prm = _mp.TURN_PARAMS[_mp.TURN_SEARCH]
    except Exception:                        # noqa: BLE001
        prm = {}
    _deg = float(prm.get("dx_ratio", 0.0)) * 120.0 if prm else None
    _cnt = int(prm.get("max_steps", 0)) if prm else None

    class _M:
        def __init__(self, v):
            self._v = v

        def group(self, _i=1):
            return str(self._v)

    m_step = _M(_deg) if _deg else None
    m_cnt = _M(_cnt) if _cnt else None
    if not m_step or not m_cnt:
        bad.append(f"{FUNC} 里找不到 _search_step_deg / _search_steps")
    else:
        step, cnt = float(m_step.group(1)), int(m_cnt.group(1))
        if abs(step - 9.0) > 0.01:
            bad.append(f"SEARCH 步长是 {step}°，作者定的是 9°（门角宽 15~20°，步长过大/过小都不对）")
        if cnt != 80:
            bad.append(f"SEARCH 步数是 {cnt}，9°×80=720°=2 圈，作者定的是 80")
        if abs(step * cnt - 720.0) > 1.0:
            bad.append(f"SEARCH 总角度 {step * cnt}° ≠ 720°（2 圈）")

    if bad:
        for b in bad:
            print(f"  X {b}")
        print("  结果：FAIL")
        return 1
    print(f"  OK {FUNC}：无禁止兜底、有重置(≤1 次)与 BLOCKED 终态、SEARCH = 9°×80 = 720°(2 圈)")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
