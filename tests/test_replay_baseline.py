# -*- coding: utf-8 -*-
"""闸门 #21 · L3：**决策金标准回归**（作者 2026-12-01 裁定 A）。

背景（作者的原始问题）：
    「如何证明我们单步调试产出的结果，在正式连续跑的时候依然可用呢」

L1/L2（`tools/dbg/step_equivalence_gate.py`）只能证明"代码结构上连续跑复用了单步"，
证明不了"判定行为没变"。本用例补上行为层：
    用 `tests/fixtures/decisions/<day>.json` 里冻结的帧 + 当时判定，
    重跑**当前代码**的同一批判据，逐条比对 kind / 门态 / 门宽 / 标题牌 / 画框 / 动作类别。

判定标准：
    · 完全一致 ⇒ PASS
    · 任何一条不一致 ⇒ FAIL（并打印"哪一帧、哪个字段、快照值 vs 现在值"）
      —— 这时只有两种合法处理：① 判定确实退化 ⇒ 修代码；② 判定是有意改进 ⇒
         重跑 `python tools/dbg/make_decision_snapshot.py` 更新快照，并在提交信息里写清原因。

帧是**调试产物**（`debug/frames/`，按 1 万帧环形回收，不进仓库）：
    快照里引用的帧不在磁盘时，本用例**跳过而不失败**，并在 skip 原因里写明缺几帧 ——
    这样"帧被回收"不会误报成"判定退化"（诚实降级，不掩盖）。

运行：
    pytest tests/test_replay_baseline.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "dbg"))

FRAMES_ROOT = ROOT / "debug" / "frames"
SNAP_DIR = ROOT / "tests" / "fixtures" / "decisions"

#: 字段容差：门宽/标题牌/画框这些数值允许抖动（OCR/模板本身有随机性），
#: 但**动作类别与门态必须严格一致** —— 那才是行为语义。
NUMERIC_TOL = {
    "door_w": 40,     # px
    "titles": 1,
    "boxes": 1,
}


def _snapshots() -> list[Path]:
    if not SNAP_DIR.is_dir():
        return []
    return sorted(SNAP_DIR.glob("*.json"))


def _frame_path(day: str, name: str) -> Path:
    return FRAMES_ROOT / day / name


def _close(a, b, tol) -> bool:
    if a is None or b is None:
        return a == b
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


@pytest.mark.parametrize("snap", _snapshots(), ids=lambda p: p.stem)
def test_decision_baseline(snap: Path) -> None:
    from replay_evidence import replay_frame  # noqa: PLC0415

    payload = json.loads(snap.read_text(encoding="utf-8"))
    day = payload.get("day") or snap.stem
    steps = payload.get("steps") or []
    assert steps, f"快照 {snap.name} 是空的"

    present = [s for s in steps if _frame_path(day, s["frame"]).is_file()]
    if not present:
        pytest.skip(f"{day}: 快照里的帧都已被回收（debug/frames/{day} 不存在或已环形淘汰）")
    if len(present) < len(steps):
        # 部分缺帧不算失败，但要写明（避免"悄悄只测了 1 帧"）
        print(f"[快照] {day}: 缺 {len(steps) - len(present)}/{len(steps)} 帧（已回收），"
              f"只比对剩下的 {len(present)} 帧")

    mismatches: list[str] = []
    for step in present:
        got = replay_frame(_frame_path(day, step["frame"]))
        # ① 严格项：界面类型、门态、动作类别
        if got.get("kind") != step["kind"]:
            mismatches.append(f"{step['frame']}: kind 快照={step['kind']} 现在={got.get('kind')}")
            continue
        if got.get("door") != step["door"]:
            mismatches.append(f"{step['frame']}: 门态 快照={step['door']} 现在={got.get('door')}")
            continue
        cls_now = _action_class(got)
        if cls_now != step["cls"]:
            mismatches.append(
                f"{step['frame']}: 动作类别 快照={step['cls']} 现在={cls_now}"
                f"（门={got.get('door')} 宽={got.get('door_w')} "
                f"标题牌={got.get('titles')} 画框={got.get('boxes')}）")
            continue
        # ② 容差项：数值允许小幅抖动
        for field, tol in NUMERIC_TOL.items():
            if not _close(got.get(field), step.get(field), tol):
                mismatches.append(
                    f"{step['frame']}: {field} 快照={step.get(field)} 现在={got.get(field)}"
                    f"（容差 {tol}）")

    if mismatches:
        detail = "\n  ".join(mismatches)
        pytest.fail(
            f"{day} 有 {len(mismatches)} 处决策漂移（快照 vs 现在代码）：\n  {detail}\n"
            f"处理方式：① 判定退化 ⇒ 修代码；② 有意改进 ⇒ "
            f"重跑 tools/dbg/make_decision_snapshot.py 更新快照并在提交信息里说明。"
        )


def _action_class(got: dict) -> str:
    kind = got.get("kind")
    door = got.get("door")
    titles = got.get("titles") or 0
    boxes = got.get("boxes") or 0
    if kind in ("kicked", "supply_popup", "item_desc", "reward_panel", "reward_popup",
                "event_panel", "event_story", "event_options", "choice_page", "station_select", "pause", "du_confirm"):
        return {"reward_popup": "popup", "event_panel": "event_ui", "event_story": "event_ui", "event_options": "event_ui",
                "choice_page": "choice", "station_select": "station"}.get(kind, "other")
    if kind == "in_run":
        if door == "open":
            return "walk_w"
        if titles > 0 or boxes > 0:
            return "turn"
        return "search"
    return "other"
