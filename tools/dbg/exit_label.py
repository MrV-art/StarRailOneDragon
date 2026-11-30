"""M3 出口标定的**离线工具**：候选收集 → 拼版看图 → 打标签 → 出分桶报表。

为什么需要
----------
11-24 最大的时间黑洞是"门"：YOLO 会把**场景装饰门**甚至**建筑**当成随意门，
而真正的出口必须以「F 交互提示」为准。要根治，得先有一批**人工确认过**的帧：

| 标签 | 含义 |
|---|---|
| ``true_exit`` | 真出口：随意门 + F 提示在（能进） |
| ``true_door_no_prompt`` | 真门但当前无 F 提示（距离远/朝向不对）—— 证明"有框≠能进" |
| ``decorative_door`` | 场景装饰门：长得像门、贴脸也没有 F 提示 |
| ``building_falsepos`` | YOLO 把墙/建筑框成门（尺寸离谱、贴合边缘） |
| ``no_door`` | 画面里确实没有门 |

工具命令::

    python tools\\dbg\\exit_label.py --collect                 # 收集候选并跑现有判据
    python tools\\dbg\\exit_label.py --sheet debug\\exit_sheet.png   # 生成缩略图拼版（带索引+框）
    python tools\\dbg\\exit_label.py --set <key> <label>       # 打标签
    python tools\\dbg\\exit_label.py --report                  # 分桶报表 + 待标定清单

状态文件：``debug/exit_labels.json``（跨会话保留，供 M3 训练/规则标定使用）。
**标签必须人工看帧确认**（AGENTS：没有亲眼确认不许声称识别正确）；``--collect`` 只给建议值。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

STATE = PROJECT / "debug" / "exit_labels.json"
LABELS = ("true_exit", "true_door_no_prompt", "decorative_door", "building_falsepos", "no_door")


# ---------------------------------------------------------------------------
def _load() -> dict:
    if STATE.is_file():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:                    # noqa: BLE001
            return {}
    return {}


def _save(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _sig(img) -> "np.ndarray":
    """16x16 灰度指纹（用于近似去重）。"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (16, 16), interpolation=cv2.INTER_AREA)


def _dedup(files: list[Path], threshold: float = 6.0, log_every: int = 0) -> list[Path]:
    """近似去重：连续/相似画面只留第一张（按 16x16 灰度平均差 < threshold 视为同画面）。

    实机录像 1 fps 会有大量几乎相同的帧（走一步、转一下），不去重没法人工标定。
    """
    kept: list[Path] = []
    sigs: list["np.ndarray"] = []
    for i, p in enumerate(files):
        img = cv2.imread(str(p))
        if img is None:
            continue
        sg = _sig(img)
        dup = False
        for prev in sigs:
            if float(np.mean(np.abs(sg.astype("int16") - prev.astype("int16")))) < threshold:
                dup = True
                break
        if not dup:
            sigs.append(sg)
            kept.append(p)
        if log_every and (i + 1) % log_every == 0:
            print(f"    去重进度 {i + 1}/{len(files)}（保留 {len(kept)}）")
    return kept


def _candidates(extra_dirs: list[Path], step: int = 1, dedup: bool = False,
                dedup_threshold: float = 6.0) -> list[Path]:
    """候选帧：fixtures 全部 + 额外目录里的 png/jpg。"""
    raw = _candidates_raw(extra_dirs)
    if step > 1:
        raw = raw[::step]
    if dedup:
        before = len(raw)
        raw = _dedup(raw, dedup_threshold, log_every=200)
        print(f"    去重：{before} → {len(raw)} 帧")
    return raw


def _candidates_raw(extra_dirs: list[Path]) -> list[Path]:
    """未过滤的候选帧列表。"""
    out: list[Path] = []
    fix = HERE / "fixtures"
    if fix.is_dir():
        for d in sorted(p for p in fix.iterdir() if p.is_dir()):
            f = d / "frame.png"
            if f.is_file():
                out.append(f)
    for d in extra_dirs:
        if d.is_file():
            out.append(d)
            continue
        if d.is_dir():
            out.extend(sorted(list(d.glob("*.png")) + list(d.glob("*.jpg"))))
    return out


def _key(p: Path) -> str:
    try:
        return str(p.relative_to(PROJECT)).replace("\\", "/")
    except ValueError:
        return str(p).replace("\\", "/")


def _suggest(res: dict) -> str:
    """按现有判据给一个**建议标签**（不是结论，必须人工确认）。"""
    door = res.get("door") or {}
    f = res.get("f_prompt") or {}
    icon = res.get("door_icon") or {}
    size = door.get("size")
    if not door.get("ok"):
        return "no_door"
    if f.get("ok") or icon.get("ok"):
        return "true_exit"
    if size and max(size) > 600:
        return "building_falsepos"       # 尺寸离谱：先把嫌疑最大的桶占上
    return "true_door_no_prompt"


# ---------------------------------------------------------------------------
def cmd_collect(extra: list[Path], only=None, step: int = 1, dedup: bool = False) -> int:
    from dbg import detectors

    detectors.warmup()
    data = _load()
    files = _candidates(extra, step=step, dedup=dedup)
    if not files:
        print("没有候选帧")
        return 2
    print(f"{'#':<3}{'文件':<56}{'建议':<22}{'现标签':<22}门/尺寸/F/图标")
    print("-" * 128)
    for i, p in enumerate(files):
        img = cv2.imread(str(p))
        if img is None:
            continue
        res = detectors.detect_all(img, only=only)
        sug = _suggest(res)
        k = _key(p)
        cur = (data.get(k) or {}).get("label", "")
        door = res.get("door") or {}
        f = res.get("f_prompt") or {}
        icon = res.get("door_icon") or {}
        entry = data.get(k) or {}
        entry.update({
            "suggest": sug,
            "door_ok": bool(door.get("ok")),
            "door_size": door.get("size"),
            "f": bool(f.get("ok")),
            "icon": bool(icon.get("ok")),
            "stage": (res.get("stage") or {}).get("stage"),
            "door_boxes": (res.get("door") or {}).get("boxes") or [],
            "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
        entry.setdefault("label", "")
        data[k] = entry
        print(f"{i:<3}{k[-52:]:<56}{sug:<22}{(cur or '（未标）'):<22}"
              f"{entry['door_ok']}/{entry['door_size']}/{entry['f']}/{entry['icon']}")
    _save(data)
    print(f"\n  已写入 {STATE}（{len(data)} 条，标签待人工确认）")
    return 0


def cmd_sheet(out: Path, cols: int, thumb: int, extra: list[Path],
              step: int = 1, dedup: bool = False) -> int:
    from dbg import detectors

    data = _load()
    files = _candidates(extra, step=step, dedup=dedup)
    if not files:
        print("没有候选帧")
        return 2
    tiles, meta = [], []
    for i, p in enumerate(files):
        img = cv2.imread(str(p))
        if img is None:
            continue
        entry = data.get(_key(p)) or {}
        if entry.get("door_boxes") is not None:
            boxes = entry.get("door_boxes") or []
            sug = entry.get("suggest") or "?"
        else:
            res = detectors.detect_all(img)
            boxes = (res.get("door") or {}).get("boxes") or []
            sug = _suggest(res)
        vis = img.copy()
        for b in boxes:
            x1, y1, x2, y2 = b
            cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 6)
        h, w = vis.shape[:2]
        scale = thumb / float(w)
        vis = cv2.resize(vis, (thumb, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
        # 顶部信息条
        _bar = vis.shape[0]
        canvas = cv2.copyMakeBorder(vis, 46, 0, 0, 0, cv2.BORDER_CONSTANT, value=(20, 20, 24))
        label = (data.get(_key(p)) or {}).get("label", "") or "?"
        text = f"#{i} {sug} | {label}"
        cv2.putText(canvas, text[:52], (8, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.75,
                    (240, 240, 240), 2, cv2.LINE_AA)
        tiles.append(canvas)
        meta.append((i, _key(p), sug, label))

    if not tiles:
        print("没有可用帧")
        return 2
    th = max(t.shape[0] for t in tiles)
    tw = max(t.shape[1] for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.zeros((rows * (th + 8), cols * (tw + 8), 3), np.uint8)
    for n, t in enumerate(tiles):
        r, c = divmod(n, cols)
        y, x = r * (th + 8), c * (tw + 8)
        sheet[y:y + t.shape[0], x:x + t.shape[1]] = t
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print(f"  拼版已生成：{out}（{len(tiles)} 帧，{cols} 列，缩略宽 {thumb}）")
    print("  逐帧索引：")
    for i, k, sug, label in meta:
        print(f"   #{i:<3} {sug:<22} {label or '（未标）':<22} {k}")
    return 0


def cmd_set(key_part: str, label: str, note: str) -> int:
    if label not in LABELS:
        print(f"✗ 标签必须在 {LABELS} 里")
        return 2
    data = _load()
    hits = [k for k in data if key_part in k]
    if not hits:
        print(f"✗ 没找到包含 {key_part!r} 的键（先跑 --collect）")
        return 2
    for k in hits:
        data[k]["label"] = label
        data[k]["verify"] = "visual"
        data[k]["note"] = note or data[k].get("note", "")
        data[k]["labeled_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        print(f"  已标：{k} → {label}")
    _save(data)
    return 0


def cmd_report() -> int:
    data = _load()
    if not data:
        print("还没有 collect 过（先跑 --collect）")
        return 2
    buckets: dict[str, list[str]] = {}
    pending: list[str] = []
    for k, v in data.items():
        lab = v.get("label") or ""
        if not lab:
            pending.append(k)
            continue
        buckets.setdefault(lab, []).append(k)
    print("=== 已确认分桶 ===")
    for lab in LABELS:
        items = buckets.get(lab) or []
        print(f"  {lab:<22} {len(items)}")
        for k in items:
            print(f"     - {k}")
    print(f"\n=== 待标定 {len(pending)} 条 ===")
    for k in pending:
        v = data[k]
        print(f"  {k}   建议={v.get('suggest')}  门={v.get('door_ok')} 尺寸={v.get('door_size')}"
              f"  F={v.get('f')} 图标={v.get('icon')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="M3 出口标定工具（离线）")
    ap.add_argument("--collect", action="store_true", help="收集候选并跑现有判据")
    ap.add_argument("--sheet", default="", help="生成缩略图拼版到该路径")
    ap.add_argument("--cols", type=int, default=3)
    ap.add_argument("--thumb", type=int, default=520)
    ap.add_argument("--set", nargs=2, metavar=("KEY", "LABEL"), help="给匹配的帧打标签")
    ap.add_argument("--note", default="", help="配合 --set 的备注")
    ap.add_argument("--report", action="store_true", help="分桶报表")
    ap.add_argument("--extra", nargs="*", default=[], help="额外帧目录或文件")
    ap.add_argument("--session", nargs="*", default=[], help="直接收 M0 session 的 frames/（可多个）")
    ap.add_argument("--step", type=int, default=1, help="每 N 帧取 1（快速抽样）")
    ap.add_argument("--dedup", action="store_true", help="近似去重（16x16 灰度差 < 阈值视为同画面）")
    ap.add_argument("--only", default="", help="只跑部分判据，逗号分隔：door,f_prompt,door_icon")
    args = ap.parse_args()

    extra = [Path(x) for x in args.extra]
    for sess in (args.session or []):
        sp = Path(sess)
        if not sp.is_absolute():
            sp = (PROJECT / sess) if (PROJECT / sess).is_dir() else sp
        frames_dir = sp / "frames" if (sp / "frames").is_dir() else sp
        extra.append(frames_dir)
    only = [x.strip() for x in (args.only or "").split(",") if x.strip()] or None
    if args.collect:
        return cmd_collect(extra, only=only, step=args.step, dedup=args.dedup)
    if args.sheet:
        return cmd_sheet(Path(args.sheet), args.cols, args.thumb, extra,
                         step=args.step, dedup=args.dedup)
    if args.set:
        return cmd_set(args.set[0], args.set[1], args.note)
    if args.report:
        return cmd_report()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
