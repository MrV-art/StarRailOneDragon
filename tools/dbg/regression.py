"""识别回归集（M1）：``fixtures/<case>/frame.png + expect.json`` → 一条命令出分数表。

用法::

    python tools\\dbg\\regression.py                 # 跑全部 case，打印表格
    python tools\\dbg\\regression.py --only prompthunt_h00
    python tools\\dbg\\regression.py --list
    python tools\\dbg\\regression.py --bootstrap      # 为缺 expect.json 的 case 生成初稿（需人工复核！）

退出码：0 = 全过；1 = 有 case 失败；2 = 没有 case。

expect.json 支持的键
--------------------
| 键 | 含义 |
|---|---|
| ``stage_ok`` / ``door_ok`` / ``f_prompt`` / ``door_icon`` / ``enemy`` | 布尔期望（精确比对） |
| ``stage_contains`` | 阶段文字里应包含的子串 |
| ``f_score_min`` / ``f_score_max`` / ``icon_score_min`` | 数值区间（防阈值抖动） |
| ``door_size_min`` / ``door_size_max`` | 门框短边（宽或高）区间，防"框到墙上" |

约定：``expect.json`` 里的期望值**必须人工看过帧**再定（AGENTS：没有亲眼确认不许声称识别正确）。
``--bootstrap`` 只是把当前值写成初稿，不代表正确。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "tools"))

FIXTURES = HERE / "fixtures"

BOOL_KEYS = {
    "stage_ok": ("stage", "ok"),
    "door_ok": ("door", "ok"),
    "f_prompt": ("f_prompt", "ok"),
    "door_icon": ("door_icon", "ok"),
    "enemy": ("enemy", "ok"),
}


def _cases() -> list[Path]:
    if not FIXTURES.is_dir():
        return []
    return sorted([p for p in FIXTURES.iterdir() if p.is_dir()], key=lambda p: p.name)


def _load_frame(case: Path):
    for name in ("frame.png", "frame.jpg"):
        p = case / name
        if p.is_file():
            img = cv2.imread(str(p))
            if img is not None:
                return img
    return None


def _get(res: dict, path) -> object:
    cur = res
    for k in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def check_case(case: Path, results: dict, expect: dict) -> list[str]:
    """返回失败原因列表（空 = 通过）。"""
    fails: list[str] = []
    for key, (res_name, field) in BOOL_KEYS.items():
        if key not in expect:
            continue
        want = bool(expect[key])
        got = bool(_get(results.get(res_name, {}), (field,)))
        if want != got:
            fails.append(f"{key}: 期望 {want} 实得 {got}（{results.get(res_name, {}).get('note', '')}）")
    if "stage_contains" in expect:
        sub = str(expect["stage_contains"])
        stage = (results.get("stage") or {}).get("stage") or ""
        if sub not in (stage or ""):
            fails.append(f"stage_contains: 期望含 {sub!r} 实得 {stage!r}")
    num = {
        "f_score_min": ("f_prompt", "score", "min"),
        "f_score_max": ("f_prompt", "score", "max"),
        "icon_score_min": ("door_icon", "score", "min"),
        "icon_score_max": ("door_icon", "score", "max"),
    }
    for key, (res_name, field, cmp) in num.items():
        if key not in expect:
            continue
        got = _get(results.get(res_name, {}), (field,))
        want = float(expect[key])
        if got is None:
            fails.append(f"{key}: 没有分数（{res_name} 未跑）")
        elif cmp == "min" and float(got) < want:
            fails.append(f"{key}: 期望 >= {want} 实得 {got}")
        elif cmp == "max" and float(got) > want:
            fails.append(f"{key}: 期望 <= {want} 实得 {got}")
    for key, cmp in (("door_size_min", "min"), ("door_size_max", "max")):
        if key not in expect:
            continue
        size = (results.get("door") or {}).get("size")
        if not size:
            fails.append(f"{key}: 没有门框尺寸（door 未检出）")
            continue
        short = min(size)
        want = int(expect[key])
        if cmp == "min" and short < want:
            fails.append(f"{key}: 短边期望 >= {want} 实得 {short}")
        if cmp == "max" and short > want:
            fails.append(f"{key}: 短边期望 <= {want} 实得 {short}")
    return fails


def bootstrap(case: Path) -> bool:
    """把当前检测结果写成 expect.json 初稿（**需人工复核**）。"""
    from dbg import detectors

    img = _load_frame(case)
    if img is None:
        print(f"  [skip] {case.name}: 没有 frame.png")
        return False
    res = detectors.detect_all(img)
    expect = {
        "stage_ok": bool((res.get("stage") or {}).get("ok")),
        "door_ok": bool((res.get("door") or {}).get("ok")),
        "f_prompt": bool((res.get("f_prompt") or {}).get("ok")),
        "door_icon": bool((res.get("door_icon") or {}).get("ok")),
        "enemy": bool((res.get("enemy") or {}).get("ok")),
    }
    stage = (res.get("stage") or {}).get("stage") or ""
    if stage:
        key = (res.get("stage") or {}).get("key")
        if key:
            expect["stage_contains"] = key[3]
    if (res.get("f_prompt") or {}).get("score") is not None:
        expect["f_score_min"] = round(max(0.0, (res["f_prompt"]["score"]) - 0.05), 3)
    doc = {
        "name": case.name,
        "source": "unknown",
        "note": "bootstrap 自动生成，必须人工看过帧后修正 source/note 与期望值",
        "expect": expect,
    }
    (case / "expect.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  [boot] {case.name}: 已写 expect.json 初稿")
    return True


def run_session(session_dir: Path, limit: int = 0, verbose: bool = False) -> int:
    """把一次 M0 session 的帧批量重跑判据（M1 验收第 3 条）。

    还能与 session 里记录的 ``detect`` 事件对比：若同帧的判定与记录不一致，
    说明"录制之后判据被改过"，逐条打印出来 —— 这正是回归集存在的意义。
    """
    from dbg import detectors

    frames_dir = session_dir / "frames"
    files = sorted(frames_dir.glob("*.jpg")) + sorted(frames_dir.glob("*.png"))
    if limit:
        files = files[:limit]
    if not files:
        print(f"{session_dir} 里没有帧")
        return 2
    # 已记录的判定（按帧序号）
    recorded: dict[int, bool] = {}
    ev_path = session_dir / "events.jsonl"
    if ev_path.is_file():
        for line in ev_path.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except Exception:                # noqa: BLE001
                continue
            if ev.get("kind") == "detect" and ev.get("frame") is not None:
                d = ev.get("data") or {}
                recorded[int(ev["frame"])] = bool(d.get("ok"))
    detectors.warmup()
    print(f"session: {session_dir.name}  帧 {len(files)}  有记录的判定 {len(recorded)} 条")
    print(f"{'帧':<8}{'door':<6}{'f':<6}{'icon':<6}{'enemy':<7}{'stage':<26}与录制对比")
    print("-" * 96)
    diffs = 0
    for i, p in enumerate(files):
        img = cv2.imread(str(p))
        if img is None:
            continue
        res = detectors.detect_all(img)
        stage = (res.get("stage") or {}).get("stage") or ""
        door_ok = bool((res.get("door") or {}).get("ok"))
        cmp = ""
        if i in recorded:
            same = (recorded[i] == door_ok)
            cmp = "一致" if same else "**不一致**"
            if not same:
                diffs += 1
        if verbose or i in recorded or args_limit_none(limit):
            print(f"{i:<8}{('Y' if door_ok else 'n'):<6}"
                  f"{('Y' if (res.get('f_prompt') or {}).get('ok') else 'n'):<6}"
                  f"{('Y' if (res.get('door_icon') or {}).get('ok') else 'n'):<6}"
                  f"{('Y' if (res.get('enemy') or {}).get('ok') else 'n'):<7}"
                  f"{stage!r:<26}{cmp}")
    print("-" * 96)
    print(f"与录制记录不一致：{diffs} 帧")
    return 0 if diffs == 0 else 1


def args_limit_none(_limit: int) -> bool:
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="M1 识别回归")
    ap.add_argument("--only", default="", help="只跑名字包含该子串的 case")
    ap.add_argument("--list", action="store_true", help="列出 case")
    ap.add_argument("--bootstrap", action="store_true", help="为缺 expect.json 的 case 生成初稿")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--session", default="", help="改为批量重跑某次 M0 session 的帧")
    ap.add_argument("--limit", type=int, default=0, help="配合 --session：只跑前 N 帧")
    args = ap.parse_args()

    if args.session:
        sp = Path(args.session)
        if not sp.is_absolute():
            sp = (PROJECT / args.session) if (PROJECT / args.session).is_dir() else sp
        return run_session(sp, limit=args.limit, verbose=args.verbose)

    cases = _cases()
    if args.list:
        print(f"共 {len(cases)} 个 case（{FIXTURES}）")
        for c in cases:
            has = "有" if (c / "expect.json").is_file() else "缺"
            print(f"  {c.name:<28} expect.json={has}")
        return 0
    if not cases:
        print(f"没有 case：{FIXTURES} 为空。")
        print("  放一个目录：fixtures/<case>/frame.png + expect.json（可用 --bootstrap 生成初稿）")
        return 2

    from dbg import detectors

    detectors.warmup()                       # YOLO/OCR 只初始化一次
    total = passed = 0
    failed_cases: list[tuple[str, list[str]]] = []
    by_source: dict[str, list[bool]] = {}
    print("=" * 96)
    print(f"{'case':<26}{'source':<8}{'结果':<6} 说明")
    print("=" * 96)
    for case in cases:
        if args.only and args.only not in case.name:
            continue
        if args.bootstrap and not (case / "expect.json").is_file():
            bootstrap(case)
        img = _load_frame(case)
        if img is None:
            print(f"{case.name:<26}{'-':<8}{'SKIP':<6} 没有 frame.png")
            continue
        res = detectors.detect_all(img)
        exp_path = case / "expect.json"
        if not exp_path.is_file():
            line = detectors.summary_line(res)
            print(f"{case.name:<26}{'-':<8}{'NOEXP':<6} {line}")
            failed_cases.append((case.name, ["缺 expect.json（可用 --bootstrap 生成初稿）"]))
            total += 1
            continue
        doc = json.loads(exp_path.read_text(encoding="utf-8"))
        expect = doc.get("expect") or {}
        source = str(doc.get("source") or "?")
        fails = check_case(case, res, expect)
        total += 1
        by_source.setdefault(source, []).append(not fails)
        if fails:
            print(f"{case.name:<26}{source:<8}{'FAIL':<6} {detectors.summary_line(res)}")
            for f in fails:
                print(f"    ✗ {f}")
            failed_cases.append((case.name, fails))
        else:
            passed += 1
            print(f"{case.name:<26}{source:<8}{'PASS':<6} {detectors.summary_line(res)}"
                  + (f"  · {doc.get('note')}" if args.verbose and doc.get('note') else ""))

    print("-" * 96)
    for src, oks in sorted(by_source.items()):
        print(f"  {src:<10} {sum(oks)}/{len(oks)} 通过")
    print(f"  合计 {passed}/{total} 通过")
    print("=" * 96)
    if failed_cases:
        print("失败清单：")
        for name, fails in failed_cases:
            print(f"  - {name}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
