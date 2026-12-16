# -*- coding: utf-8 -*-
"""人工指点路径记录器 —— 每做一步就落一张帧 + OCR + 状态，供事后整理成状态机表。

作者 2026-12-09 的要求：路径"没有那么简单"，所以**不猜**，边点边记。

用法（在一条龙仓库根、用它的 venv）：

    python tools/dbg/path_recorder.py snap "初始：选择惊世奇迹"
    python tools/dbg/path_recorder.py click 1264 1490 --note "点左卡"
    python tools/dbg/path_recorder.py clicktext 确认 --note "确认"
    python tools/dbg/path_recorder.py esc --note "ESC 试试"
    python tools/dbg/path_recorder.py show            # 打印已记录步骤

每次动作都会：截图（4K 全图 JPEG q90）→ OCR 全文 → detect_state() → 追加一行 JSONL。
输出目录：``D:\\_GAME_miHoYoAutomation\\debug_shots\\path_record\\<会话时间戳>\\``

刻意不做的事：不自动连点、不猜下一步。**每个动作都由作者指定**。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
OUT_ROOT = r"D:\_GAME_miHoYoAutomation\debug_shots\path_record"

sys.path.insert(0, os.path.join(REPO, "src"))
os.chdir(REPO)


#: 按状态归档的素材根目录（每次 snap 自动复制一份）
STATE_ROOT = r"D:\_GAME_miHoYoAutomation\debug_shots\state_samples"


def _archive_by_state(state: str, img_path: str, texts: str) -> str:
    """把一帧按状态归档到 state_samples/<state>/，并追加 index.jsonl（同状态只留第一张）。"""
    if not state or state in ("?", "unknown") or not img_path:
        return ""
    import shutil

    d = os.path.join(STATE_ROOT, state)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, os.path.basename(img_path))
    if os.path.isfile(dst):
        return dst
    try:
        shutil.copy2(img_path, dst)
    except Exception as e:  # noqa: BLE001
        print("  归档失败：%s: %s" % (type(e).__name__, e))
        return ""
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "state": state,
        "frame": dst,
        "texts": (texts or "")[:400],
    }
    with open(os.path.join(STATE_ROOT, "index.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("  归档 → state_samples/%s/%s" % (state, os.path.basename(dst)))
    return dst


def _now_tag() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _session_dir() -> str:
    """同一次对话用同一个目录：取当天最新目录，超过 2 小时就新建。"""
    os.makedirs(OUT_ROOT, exist_ok=True)
    dirs = sorted(d for d in os.listdir(OUT_ROOT) if os.path.isdir(os.path.join(OUT_ROOT, d)))
    if dirs:
        last = os.path.join(OUT_ROOT, dirs[-1])
        age = time.time() - os.path.getmtime(os.path.join(last, "path.jsonl")) if os.path.exists(
            os.path.join(last, "path.jsonl")
        ) else 1e9
        if age < 2 * 3600:
            return last
    new = os.path.join(OUT_ROOT, _now_tag())
    os.makedirs(new, exist_ok=True)
    return new


def _snapshot(tag: str, note: str, action: str = "") -> dict:
    import cv2

    from sr_od.app.div_uni.m7a_port import ui_flow as F

    d = _session_dir()
    frame = None
    try:
        from sr_od.app.div_uni.m7a_compat.frame_ops import screenshot

        frame = screenshot()
    except Exception as e:  # noqa: BLE001
        print(f"  截图失败：{type(e).__name__}: {e}")

    img_name = ""
    if frame is not None:
        img_name = f"{_now_tag()}_{tag}.jpg"
        cv2.imwrite(os.path.join(d, img_name), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])

    state, texts = "?", ""
    try:
        state = F.detect_state()
        texts = F._ocr_texts()  # noqa: SLF001
    except Exception as e:  # noqa: BLE001
        texts = f"(OCR 失败：{type(e).__name__})"

    # ★ 2026-12-10：顺手按状态归档（以后每个状态都有素材，不靠人记）
    if img_name:
        _archive_by_state(state, os.path.join(d, img_name), texts)

    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "tag": tag,
        "action": action,
        "note": note,
        "state": state,
        "frame": img_name,
        "texts": texts,
    }
    with open(os.path.join(d, "path.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"  state={state}")
    print(f"  文本={texts[:220]}")
    print(f"  帧={img_name or '（无）'}")
    print(f"  目录={d}")
    return rec


def _ensure_fg() -> None:
    try:
        from sr_od.app.div_uni.m7a_port import runner as R

        R._ensure_foreground()  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass


def cmd_snap(args) -> int:
    note = args[0] if args else ""
    print(f"[snap] {note}")
    _ensure_fg()
    _snapshot("snap", note)
    return 0


def cmd_click(args) -> int:
    if len(args) < 2:
        print("用法：click <x> <y> [--note 文字]")
        return 2
    x, y = int(args[0]), int(args[1])
    note = ""
    if "--note" in args:
        note = args[args.index("--note") + 1]
    print(f"[click] ({x},{y}) {note}")
    _ensure_fg()
    from sr_od.app.div_uni.m7a_compat.frame_ops import click_phys

    click_phys(x, y, settle=1.8)
    time.sleep(0.8)
    _snapshot("click", note, action=f"click({x},{y})")
    return 0


def cmd_clicktext(args) -> int:
    if not args:
        print("用法：clicktext <文字> [--note 文字]")
        return 2
    target = args[0]
    note = ""
    if "--note" in args:
        note = args[args.index("--note") + 1]
    print(f"[clicktext] 「{target}」 {note}")
    _ensure_fg()
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU

    hit = None
    for _ in range(3):
        hit = DU.ocr_find(target, tries=2, interval=0.6)
        if hit:
            break
        time.sleep(0.8)
    if not hit:
        print(f"  ✗ 没找到「{target}」，未点击")
        _snapshot("miss", note, action=f"clicktext_miss({target})")
        return 1
    x, y = int(hit[0]), int(hit[1])
    print(f"  命中 @物理({x},{y})")
    DU.click_phys(x, y, settle=1.8)
    time.sleep(0.8)
    _snapshot("clicktext", note, action=f"clicktext({target}@{x},{y})")
    return 0


def cmd_esc(args) -> int:
    note = args[0] if args else ""
    print(f"[esc] {note}")
    _ensure_fg()
    from sr_od.app.div_uni.m7a_compat import auto

    auto.press_key("esc")
    time.sleep(1.6)
    _snapshot("esc", note, action="ESC")
    return 0


def cmd_show(args) -> int:
    d = _session_dir()
    p = os.path.join(d, "path.jsonl")
    if not os.path.exists(p):
        print("还没有记录")
        return 0
    print(f"目录：{d}\n")
    for i, line in enumerate(open(p, encoding="utf-8"), 1):
        r = json.loads(line)
        print(f"{i:2}. [{r['state']:6}] {r['action'] or '-':28} {r['note']}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, rest = argv[1], argv[2:]
    table = {"snap": cmd_snap, "click": cmd_click, "clicktext": cmd_clicktext, "esc": cmd_esc, "show": cmd_show}
    fn = table.get(cmd)
    if fn is None:
        print(f"未知命令：{cmd}\n")
        print(__doc__)
        return 2
    return fn(rest)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
