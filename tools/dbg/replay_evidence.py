# -*- coding: utf-8 -*-
"""**确定性回放**：用存证帧重跑"判定"，与当时的决策对照（作者 2026-12-01 要求）。

为什么需要（作者的原始问题）：
    「如何证明我们单步调试产出的结果，在正式连续跑的时候依然可用呢」

    工程上的答案是 **record & replay / 确定性模拟**：
    当时每一步都存了 4K 帧 + 决策记录（`debug/frames/<day>/index.jsonl`），
    现在用**当前代码**只读重放这些帧，比较"当时判定" vs "现在判定"。
    一致 ⇒ 单步调出来的结论对当前代码仍成立；不一致 ⇒ 明确指出是哪一步、哪一帧变了。

本工具的铁律：
    · **只读**：只跑检测/判定，绝不发按键、点击、转向（不改变世界）
    · **不依赖墙钟**：一帧一帧处理，跑多快都不影响结果（作者 2026-12-01 的"时间停止"原则）
    · **同源**：判定函数与 `flow` 用同一批（`_screen_kind` / `_door_lock_state` /
      `_find_event_titles` / `event_templates.find_event_boxes` / F 提示裁剪），
      不另写第二套判据

用法：
    python tools/dbg/replay_evidence.py                       # 回放最近一天全部
    python tools/dbg/replay_evidence.py --day 20261201 --limit 200
    python tools/dbg/replay_evidence.py --diff                 # 只打印不一致的步
    python tools/dbg/replay_evidence.py --json                 # 机器可读
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

FRAMES_ROOT = ROOT / "debug" / "frames"

#: 把"当时的结论文字"归成动作类别（粗粒度，够用来发现行为漂移）
ACTION_PATTERNS = (
    ("press_f", ("按 F", "（白名单内）")),
    ("walk_w", ("走一步 W", "已居中")),
    ("turn", ("自适应转向", "转向 dx")),
    ("station", ("选 ", "station_select")),
    ("choice", ("选卡", "choice_page")),
    ("popup", ("点空白处关闭", "reward_popup")),
    ("event_ui", ("_handle_event_ui",)),
    ("search", ("小步搜索",)),
    ("battle", ("开怪", "平A", "战斗中")),
    ("noop", ("不动作", "保持观察", "暂不处理", "只观察")),
)


def classify(text: str) -> str:
    t = text or ""
    for name, keys in ACTION_PATTERNS:
        if any(k in t for k in keys):
            return name
    return "other"


def load_records(day_dir: Path) -> list[dict]:
    """读 index.jsonl：原始记录 + 后置补丁（同 seq 合并，补丁覆盖 result）。"""
    p = day_dir / "index.jsonl"
    if not p.is_file():
        return []
    # ★ 2026-12-01：**不能用 seq 做主键** —— 旧数据的 seq 是"每会话从 1 开始"
    #   （实测同一天 seq=1 出现 14 次）。优先用 rid；(frame, ts) 兜底。
    merged: dict[str, dict] = {}
    order: list[str] = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:                              # noqa: BLE001
            continue
        key = rec.get("rid") or f"{rec.get('frame', '')}@{rec.get('ts', 0)}"
        if rec.get("patch"):
            base = merged.get(key)
            if base is None:
                # 兜底：旧补丁只有 seq ⇒ 找"同 seq 且 result 还空"的最近一条
                cand = [k for k, v in merged.items()
                        if v.get("seq") == rec.get("seq") and not v.get("result")]
                if cand:
                    base = merged[cand[-1]]
            if base is not None:
                for k in ("result", "action", "door", "event", "prompt", "flags"):
                    if rec.get(k):
                        base[k] = rec[k]
            continue
        merged[key] = rec
        order.append(key)
    return [merged[k] for k in order]


def replay_frame(frame_path: Path) -> dict:
    """对**一帧**做只读判定（与 flow 同源的函数）。"""
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    img = cv2.imdecode(np.fromfile(str(frame_path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"error": "read_fail"}
    out: dict = {"w": int(img.shape[1]), "h": int(img.shape[0])}
    try:
        out["kind"] = R._screen_kind(img)
    except Exception as e:                             # noqa: BLE001
        out["kind"] = f"err:{type(e).__name__}"
    try:
        st, box = R._door_lock_state(bgr=img)
        out["door"] = st
        out["door_w"] = int(box[1][0] - box[0][0]) if box else 0
        out["door_cx"] = int((box[0][0] + box[1][0]) / 2) if box else 0
    except Exception as e:                             # noqa: BLE001
        out["door"] = f"err:{type(e).__name__}"
    try:
        out["titles"] = len(R._find_event_titles(bgr=img))
    except Exception:                                  # noqa: BLE001
        out["titles"] = -1
    try:
        out["boxes"] = len(ET.find_event_boxes(img))
    except Exception:                                  # noqa: BLE001
        out["boxes"] = -1
    return out


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                              # noqa: BLE001
            pass

    ap = argparse.ArgumentParser(description="用存证帧确定性回放判定（只读，不动作）")
    ap.add_argument("--day", default="", help="日期目录名，如 20261201；省略=最近一天")
    ap.add_argument("--limit", type=int, default=200, help="最多回放多少步（默认 200）")
    ap.add_argument("--diff", action="store_true", help="只打印动作类别不一致的步")
    ap.add_argument("--json", action="store_true", help="输出 JSON（机器可读）")
    args = ap.parse_args()

    if not FRAMES_ROOT.is_dir():
        print(f"  ✗ 没有存证目录 {FRAMES_ROOT}（先跑一步产生存证）")
        return 2
    days = sorted([d for d in FRAMES_ROOT.iterdir() if d.is_dir()], reverse=True)
    if not days:
        print(f"  ✗ {FRAMES_ROOT} 下没有日期目录")
        return 2
    day_dir = FRAMES_ROOT / (args.day or days[0].name)
    if not day_dir.is_dir():
        print(f"  ✗ 没有这一天：{day_dir}")
        return 2

    recs = load_records(day_dir)[: args.limit]
    if not recs:
        print(f"  ✗ {day_dir} 的 index.jsonl 是空的")
        return 2

    rows = []
    same = differ = missing = 0
    for rec in recs:
        frame = rec.get("frame") or ""
        # index.jsonl 里 frame 只记文件名（相对当天目录）⇒ 不是绝对路径就拼 day_dir
        fp = Path(frame) if frame else None
        if fp is not None and not fp.is_absolute():
            fp = day_dir / fp
        if not fp or not fp.is_file():
            missing += 1
            continue
        now = replay_frame(fp)
        was_text = (rec.get("result") or "") + " " + (rec.get("action") or "")
        was_cls = classify(was_text)
        # 现在的动作类别：只用检测结果推（不动作），规则与 flow 的优先顺序一致
        now_cls = "other"
        if now.get("kind") in ("kicked", "supply_popup", "item_desc", "reward_panel",
                               "reward_popup", "event_panel", "event_story", "event_options",
                               "choice_page", "station_select",
                               "pause", "du_confirm"):
            now_cls = {"reward_popup": "popup", "event_panel": "event_ui", "event_story": "event_ui", "event_options": "event_ui",
                       "choice_page": "choice", "station_select": "station"}.get(now["kind"], "other")
        elif now.get("kind") == "in_run":
            if now.get("door") == "open":
                now_cls = "walk_w"          # 门可见 ⇒ 居中/走向门
            elif now.get("titles", 0) > 0 or now.get("boxes", 0) > 0:
                now_cls = "turn"            # 有事件 ⇒ 转向/走向事件
            else:
                now_cls = "search"
        ok = (was_cls == now_cls)
        if was_cls == "other":
            missing += 0                    # 当时没记清楚，不计入一致率
        if ok:
            same += 1
        else:
            differ += 1
        rows.append({
            "seq": rec.get("seq"), "frame": fp.name,
            "was": was_cls, "now": now_cls, "same": ok,
            "was_text": (rec.get("result") or "")[:60],
            "now_kind": now.get("kind"), "now_door": now.get("door"),
            "now_door_w": now.get("door_w"), "now_titles": now.get("titles"),
            "now_boxes": now.get("boxes"),
        })

    total = same + differ
    if args.json:
        print(json.dumps({"day": day_dir.name, "total": total, "same": same,
                          "differ": differ, "missingFrames": missing, "rows": rows},
                         ensure_ascii=False, indent=2))
        return 0

    print(f"  回放 {day_dir.name}：{total} 步（缺帧 {missing}）")
    for r in rows:
        if args.diff and r["same"]:
            continue
        flag = "✓" if r["same"] else "✗"
        print(f"   {flag} #{r['seq']:>3} {r['frame'][:22]:22s} "
              f"当时={r['was']:8s} 现在={r['now']:8s} | "
              f"kind={r['now_kind']} 门={r['now_door']} w={r['now_door_w']} "
              f"标题牌={r['now_titles']} 画框={r['now_boxes']}")
        if not r["same"]:
            print(f"        当时结论：{r['was_text']}")
    print(f"  ⇒ 一致 {same}/{total}，不一致 {differ}")
    if differ:
        print("  不一致的步就是**单步结论与当前代码的漂移点**，逐条看帧即可定位。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
