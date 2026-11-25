"""M0 命令行：``replay`` / ``info`` / ``selftest``。

用法::

    python tools\\dbg\\cli.py selftest                 # 离线自测（不开游戏）
    python tools\\dbg\\cli.py replay                  # 最近一个 session 生成回放页
    python tools\\dbg\\cli.py replay debug\\sessions\\xxx
    python tools\\dbg\\cli.py info                   # 最近一个 session 摘要
"""

from __future__ import annotations

import argparse
import json
import sys

# 本机控制台 GBK：先设 errors=replace，避免 ✓/✗/⇒ 让整次运行崩掉
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "tools"))

from dbg.replay import _load, build_replay  # noqa: E402

DEFAULT_ROOT = PROJECT / "debug" / "sessions"


def latest_session(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    dirs = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    return dirs[0] if dirs else None


def resolve(session: str | None) -> Path | None:
    if session:
        p = Path(session)
        if not p.is_absolute():
            cand = PROJECT / session
            p = cand if cand.exists() else p
        return p if p.is_dir() else None
    return latest_session(DEFAULT_ROOT)


def cmd_replay(args) -> int:
    sess = resolve(args.session)
    if not sess:
        print("找不到 session（先跑一次 attach 录制，或指定目录）")
        return 2
    out = build_replay(sess, inline=bool(args.inline))
    print(f"回放页已生成：{out}")
    print(f"  会话目录：{sess}")
    return 0


def cmd_info(args) -> int:
    sess = resolve(args.session)
    if not sess:
        print("找不到 session")
        return 2
    meta, events = _load(sess)
    print(f"会话：{sess.name}")
    print(f"  开始：{meta.get('started_at')}   时长：{meta.get('duration_s')}s")
    print(f"  帧数：{len(meta.get('frame_files') or [])}   事件数：{len(events)}")
    extra = meta.get("extra") or {}
    for k in ("note", "real_resolution", "git_commit", "python"):
        if extra.get(k):
            print(f"  {k}: {extra[k]}")
    kinds = Counter(e.get("kind") for e in events)
    print("  事件类型：" + "，".join(f"{k}×{v}" for k, v in kinds.most_common()))
    det = [e for e in events if e.get("kind") == "detect"]
    if det:
        print("  最近 5 条识别事件：")
        for e in det[-5:]:
            d = e.get("data") or {}
            print(f"    {e.get('rel'):>7}s  {d.get('name')}  ok={d.get('ok')}  {d.get('note', '')}")
    snaps = [e for e in events if e.get("kind") == "snapshot"]
    if snaps:
        print("  事故快照：")
        for e in snaps:
            print(f"    {e.get('rel'):>7}s  {(e.get('data') or {}).get('reason')}")
    return 0


def cmd_regression(args) -> int:
    from dbg import regression as rg

    argv = ["regression"]
    if getattr(args, "only", ""):
        argv += ["--only", args.only]
    if getattr(args, "list", False):
        argv += ["--list"]
    if getattr(args, "bootstrap", False):
        argv += ["--bootstrap"]
    old = sys.argv
    try:
        sys.argv = argv
        return rg.main()
    finally:
        sys.argv = old


def cmd_selftest(_args) -> int:
    from dbg import selftest as st

    return st.main()


def main() -> int:
    ap = argparse.ArgumentParser(description="M0 录制回放工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("replay", help="生成 replay.html")
    p.add_argument("session", nargs="?", help="session 目录（默认取最新）")
    p.add_argument("--inline", action="store_true",
                   help="把帧内联进 HTML（浏览器禁 file:// 子资源时用；手机也能看）")
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("info", help="打印 session 摘要")
    p.add_argument("session", nargs="?", help="session 目录（默认取最新）")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("selftest", help="离线自测")
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser("regression", help="识别回归（fixtures）")
    p.add_argument("--only", default="", help="只跑名字含该子串的 case")
    p.add_argument("--list", action="store_true", help="列出 case")
    p.add_argument("--bootstrap", action="store_true", help="为缺 expect.json 的 case 生成初稿")
    p.set_defaults(func=cmd_regression)

    args = ap.parse_args()
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
