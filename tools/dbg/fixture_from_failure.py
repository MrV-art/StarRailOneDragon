"""失败帧 → **待审**回归 fixture（自动采集，人工/代理核对后一键转正）。

为什么要闸门
------------
回归集 ``tools/dbg/fixtures/`` 是**权威判据**（13 例，改判据必须全绿）。自动把失败帧塞进去，
就会把"当前的错误行为"当成正确答案（项目规矩：没有亲眼确认不许声称识别正确）。
所以自动采集写到 ``fixtures_pending/``，``expect.json`` 标 ``reviewed: false``，
核对画框无误后再 ``--promote`` 转正。

用法::

    # ① 从一次失败快照采集（m2_live 失败时会自动调用）
    python tools\\dbg\\fixture_from_failure.py --failure debug\\failures\\20261127-0049-xxx

    # ② 直接从任意帧采集
    python tools\\dbg\\fixture_from_failure.py --frame debug\\probe\\020054_enter_door.png --tag door_near

    # ③ 看待审队列 / 转正
    python tools\\dbg\\fixture_from_failure.py --list
    python tools\\dbg\\fixture_from_failure.py --promote 20261127-004912-push_to_2of13

产物（每个 pending 目录）
-------------------------
* ``frame.png`` —— 统一成 1920x1080 的 PNG（回归集只吃 png/jpg）
* ``expect.json`` —— ``regression.bootstrap`` 生成的初稿 + ``reviewed:false`` / ``source`` / ``auto:true``
* ``annotated.png`` —— **画框**（绿框=命中的判据，红字=分数），核对用（见 game-vision-verify 三件套）
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
FIXTURES = HERE / "fixtures"                 # 权威回归集（转正后进这里）
PENDING = HERE / "fixtures_pending"          # 待审队列
FAILURES = PROJECT / "debug" / "failures"

# 三个根都要在 path 上：
#   tools/       —— 为 `import dbg`（dbg 是 tools/dbg 这个包）
#   tools/dbg    —— 为 `import regression` / `import release_keys`
#   src/         —— 为 sr_od.*（detectors 会用到线上判据）
if str(PROJECT / "tools") not in sys.path:
    sys.path.insert(0, str(PROJECT / "tools"))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(PROJECT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT / "src"))


def _find_frame_in(failure_dir: Path) -> Path | None:
    """失败目录里优先用 ``at_abort.png``（中止瞬间的实时帧），其次 ``last_recorded.jpg``。"""
    for name in ("at_abort.png", "last_recorded.jpg", "frame.png"):
        p = failure_dir / name
        if p.is_file():
            return p
    cands = sorted([p for p in failure_dir.glob("*")
                    if p.suffix.lower() in (".png", ".jpg")])
    return cands[0] if cands else None


def _annotate(frame, res: dict) -> "object":
    """画框：命中的判据绿框 + 名称/分数（核对用，不是给别人看的装饰）。"""
    import cv2

    vis = frame.copy()
    h, w = vis.shape[:2]
    # 中心十字：核对坐标时用（"识别错了"往往靠它一眼看出来）
    cv2.line(vis, (w // 2 - 18, h // 2), (w // 2 + 18, h // 2), (0, 220, 255), 2)
    cv2.line(vis, (w // 2, h // 2 - 18), (w // 2, h // 2 + 18), (0, 220, 255), 2)
    # 阶段行文字（在左上角标注，方便核对 OCR 与画面是否一致）
    stage = ((res or {}).get("stage") or {}).get("stage") or ""
    if stage:
        cv2.rectangle(vis, (0, 0), (min(w, 640), 34), (20, 20, 20), -1)
        cv2.putText(vis, f"stage={stage}", (8, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.62, (120, 255, 120), 2)
    for name, r in (res or {}).items():
        if not isinstance(r, dict) or not r.get("ok"):
            continue
        # 三种形态都要支持：box=((x1,y1),(x2,y2)) / boxes=[[x1,y1,x2,y2],...] / points
        rects = []
        if r.get("boxes"):
            for b in r["boxes"]:
                if isinstance(b, (list, tuple)) and len(b) == 4:
                    rects.append(tuple(int(v) for v in b))
        else:
            box = r.get("box") or r.get("points")
            if isinstance(box, (list, tuple)) and len(box) == 2:
                try:
                    (x1, y1), (x2, y2) = box
                    rects.append((int(x1), int(y1), int(x2), int(y2)))
                except Exception:            # noqa: BLE001
                    pass
        for (x1, y1, x2, y2) in rects:
            cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 2)
            label = f"{name} {r.get('score', '')}"
            cv2.putText(vis, label, (x1, max(14, y1 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
    return vis


def _label_guess(res: dict) -> str:
    """判据里带出来的 F 提示标签（有就用，没有返回空）。"""
    for key in ("f_label", "label"):
        v = (res or {}).get(key)
        if isinstance(v, str) and v:
            return v
    return ""


def capture(frame_path: Path | str, tag: str, note: str = "", source: str = "") -> Path | None:
    """采集一帧到待审队列；返回 pending 目录（失败返回 None）。"""
    import cv2

    from dbg import detectors

    fp = Path(frame_path)
    if not fp.is_file():
        print(f"  ✗ 帧不存在：{fp}")
        return None
    img = cv2.imread(str(fp))
    if img is None:
        print(f"  ✗ 读不了帧：{fp}")
        return None

    # 去重：同一帧（sha256 相同）已经在待审或权威集里就不再重复采集
    import hashlib

    sha = hashlib.sha256(img.tobytes()).hexdigest()
    for root in (PENDING, FIXTURES):
        if not root.is_dir():
            continue
        for case in root.glob("*"):
            f = case / "frame.png"
            if not f.is_file():
                continue
            try:
                other = cv2.imread(str(f))
                if other is not None and other.shape == img.shape:
                    if hashlib.sha256(other.tobytes()).hexdigest() == sha:
                        print(f"  ↺ 同一帧已存在（{case.name}）⇒ 跳过")
                        return case
            except Exception:                # noqa: BLE001
                continue

    PENDING.mkdir(parents=True, exist_ok=True)
    safe_tag = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in (tag or "case"))[:40]
    d = PENDING / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe_tag}"
    d.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(d / "frame.png"), img)

    # 用回归集自己的 bootstrap 写初稿（保证 schema 与权威集一致）
    import regression

    regression.bootstrap(d)

    # 标注：reviewed=false + 来源 + 画框
    exp_path = d / "expect.json"
    if exp_path.is_file():
        doc = json.loads(exp_path.read_text(encoding="utf-8"))
    else:
        doc = {"name": d.name, "expect": {}}
    doc["auto"] = True
    doc["reviewed"] = False
    doc["source"] = source or str(fp)
    doc["note"] = (note or "自动采集自失败快照") + "；核对 annotated.png 的画框后 --promote 转正"
    doc["captured_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    exp_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        res = detectors.detect_all(img)
        cv2.imwrite(str(d / "annotated.png"), _annotate(img, res))
        # 可疑标记：这类帧最容易"把误检当正确答案"，审阅时要重点看
        door = res.get("door") or {}
        suspects = []
        if door.get("ok") and not (res.get("f_prompt") or {}).get("ok") \
                and not (res.get("door_icon") or {}).get("ok"):
            suspects.append("door_ok_but_no_F_or_icon（疑似误检）")
        if (res.get("f_prompt") or {}).get("ok") and not _label_guess(res):
            suspects.append("F_prompt_without_label")
        if suspects:
            doc2 = json.loads(exp_path.read_text(encoding="utf-8"))
            doc2["suspect"] = suspects
            exp_path.write_text(json.dumps(doc2, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  ⚠ 可疑：{suspects}")
    except Exception as exc:                 # noqa: BLE001
        print(f"  ⚠ 画框失败（不影响采集）：{type(exc).__name__}: {exc}")

    print(f"  → 待审 fixture：{d}")
    print(f"     核对：{d / 'annotated.png'}   转正：--promote {d.name}")
    return d


def list_pending() -> int:
    dirs = sorted([p for p in PENDING.glob("*") if p.is_dir()]) if PENDING.is_dir() else []
    if not dirs:
        print("  待审队列为空")
        return 0
    print(f"  待审 fixture：{len(dirs)} 个（{PENDING}）")
    for d in dirs:
        exp = {}
        try:
            exp = (json.loads((d / "expect.json").read_text(encoding="utf-8")).get("expect") or {})
        except Exception:                    # noqa: BLE001
            pass
        print(f"    {d.name:<44} stage_contains={exp.get('stage_contains')!r} "
              f"door={exp.get('door_ok')} f={exp.get('f_prompt')}")
    return len(dirs)


def promote(pending_id: str) -> int:
    src = PENDING / pending_id
    if not src.is_dir():
        print(f"  ✗ 没有这个待审项：{src}")
        return 1
    dst = FIXTURES / pending_id
    if dst.exists():
        print(f"  ✗ 回归集里已存在：{dst}")
        return 1
    FIXTURES.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)
    exp_path = dst / "expect.json"
    doc = json.loads(exp_path.read_text(encoding="utf-8"))
    doc["reviewed"] = True
    doc["note"] = str(doc.get("note", "")).replace("；核对 annotated.png 的画框后 --promote 转正", "")
    exp_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  ✓ 已转正：{dst}")
    print("    现在跑 python tools\\dbg\\cli.py regression 确认它不破坏既有 13 例")
    return 0


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="失败帧 → 待审回归 fixture")
    ap.add_argument("--failure", default="", help="失败快照目录（debug/failures/<x>）")
    ap.add_argument("--frame", default="", help="直接给一帧")
    ap.add_argument("--tag", default="failure", help="命名标记")
    ap.add_argument("--note", default="", help="备注")
    ap.add_argument("--list", action="store_true", help="列待审队列")
    ap.add_argument("--promote", default="", help="把待审项转正（给目录名）")
    args = ap.parse_args()

    if args.list:
        return 0 if list_pending() >= 0 else 1
    if args.promote:
        return promote(args.promote)
    if args.failure:
        fd = Path(args.failure)
        if not fd.is_absolute():
            fd = PROJECT / fd
        frame = _find_frame_in(fd)
        if frame is None:
            print(f"  ✗ {fd} 里没有帧")
            return 1
        return 0 if capture(frame, args.tag or fd.name, args.note, source=str(fd)) else 1
    if args.frame:
        return 0 if capture(Path(args.frame), args.tag, args.note) else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
