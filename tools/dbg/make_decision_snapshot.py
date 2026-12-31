# -*- coding: utf-8 -*-
"""生成「决策金标准快照」（闸门 #21 的 L3 层，作者 2026-12-01 裁定 A）。

想法（record & replay / golden master）：
    今天已经验证过的每一步决策，把「这一帧 + 当前代码给出的判定」冻结成一份快照。
    以后任何人改判据，`tests/test_replay_baseline.py` 会重放同一批帧并逐条比对；
    判定变了就是回归（要么改回来，要么明确更新快照并在提交信息里说明原因）。

快照里存什么（只存**判定**，不存"当时人怎么想"）：
    frame        帧文件名（相对 debug/frames/<day>/）
    kind         界面类型
    door         门态（open/closed/None）
    door_w       门框宽度
    titles       标题牌个数
    boxes        事件画框个数
    cls          归纳后的动作类别（walk_w / turn / press_f / station / …）

用法：
    python tools/dbg/make_decision_snapshot.py --day 20261201 --limit 24
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "dbg"))

FRAMES_ROOT = ROOT / "debug" / "frames"
SNAP_DIR = ROOT / "tests" / "fixtures" / "decisions"


def action_class(kind: str, door, titles: int, boxes: int) -> str:
    """把判定归纳成动作类别（规则与 flow 的优先顺序一致，只做粗粒度归类）。"""
    if kind in ("kicked", "supply_popup", "item_desc", "reward_panel", "reward_popup",
                "event_panel", "event_story", "event_options", "choice_page", "station_select", "pause", "du_confirm"):
        return {"reward_popup": "popup", "event_panel": "event_ui", "event_story": "event_ui", "event_options": "event_ui",
                "choice_page": "choice", "station_select": "station"}.get(kind, "other")
    if kind == "in_run":
        if door == "open":
            return "walk_w"
        if (titles or 0) > 0 or (boxes or 0) > 0:
            return "turn"
        return "search"
    return "other"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="生成决策金标准快照")
    ap.add_argument("--day", default="", help="日期目录名，省略=最近一天")
    ap.add_argument("--limit", type=int, default=24, help="最多取多少步（默认 24）")
    args = ap.parse_args()

    from replay_evidence import load_records, replay_frame  # noqa: PLC0415

    days = sorted([d for d in FRAMES_ROOT.iterdir() if d.is_dir()], reverse=True) \
        if FRAMES_ROOT.is_dir() else []
    if not days:
        print(f"  X 没有存证目录 {FRAMES_ROOT}")
        return 2
    day_dir = FRAMES_ROOT / (args.day or days[0].name)
    recs = load_records(day_dir)
    # ★ 2026-12-01：**按动作类别分层抽样**（不是取前 N 条，也不是纯均匀抽样）。
    #   实测：纯均匀抽样 10 条里 9 条仍是 walk_w —— 因为当天帧绝大多数是"走门"。
    #   回放集的价值在**覆盖面**，所以先按当时结论归类，再在每类里均匀取。
    from replay_evidence import classify  # noqa: PLC0415

    groups: dict[str, list[dict]] = {}
    for rec in recs:
        cls = classify((rec.get("result") or "") + " " + (rec.get("action") or ""))
        groups.setdefault(cls, []).append(rec)
    per = max(1, args.limit // max(1, len(groups)))
    picked: list[dict] = []
    for cls, items in groups.items():
        if len(items) > per:
            step = len(items) / float(per)
            items = [items[min(len(items) - 1, int(i * step))] for i in range(per)]
        picked.extend(items)
    # 类别多时按顺序截断；类别少时再用剩余名额补（保持覆盖优先）
    picked.sort(key=lambda r: r.get("ts") or 0)
    recs = picked[: args.limit]
    if not recs:
        print(f"  X {day_dir} 没有记录")
        return 2

    rows = []
    for rec in recs:
        frame = rec.get("frame") or ""
        if not frame:
            continue
        fp = Path(frame)
        if not fp.is_file():
            fp = day_dir / frame
        if not fp.is_file():
            print(f"  跳过（帧已回收）：{frame}")
            continue
        got = replay_frame(fp)
        rows.append({
            "frame": fp.name,
            "kind": got.get("kind"),
            "door": got.get("door"),
            "door_w": got.get("door_w"),
            "titles": got.get("titles"),
            "boxes": got.get("boxes"),
            "cls": action_class(got.get("kind"), got.get("door"),
                                got.get("titles"), got.get("boxes")),
        })

    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    out = SNAP_DIR / f"{day_dir.name}.json"
    payload = {"day": day_dir.name, "limit": args.limit, "steps": rows}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✓ 快照已写：{out.relative_to(ROOT)}（{len(rows)} 步）")
    for r in rows:
        print(f"    {r['frame'][:24]:24s} kind={r['kind']} door={r['door']} "
              f"w={r['door_w']} cls={r['cls']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
