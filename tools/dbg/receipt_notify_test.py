"""⑤b「升级到人」+ ⑦「结构化回执」的离线回归。

按 skill `closed-loop-workflow` 的两条清单项：

* **⑤b** 卡住且自动恢复无效时**必须能叫人**（发纯文本邮件 + 先留现场标记），
  且：绝不抛异常、有冷却（防邮件风暴）、脚本缺失也不炸。
* **⑦** 每轮闭环写一条 `receipt`（observe / action / verify / result），
  `result` 必须是**命名终态**。
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []

RESULT_ENUM = {"success", "clean_noop", "blocked", "exhausted", "stagnated", "error"}


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    from sr_od.app.div_uni.m7a_compat import dbg
    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("升级到人（⑤b）+ 结构化回执（⑦）离线回归")
    print("=" * 70)

    # ---------- ⑦ 回执 ----------
    events: list[tuple[str, dict]] = []
    _saved_event = dbg._sink if hasattr(dbg, "_sink") else None
    try:
        # 直接劫持 dbg 内部的 event 写入口
        orig_event = dbg.event
        dbg.event = lambda kind, **fields: events.append((kind, dict(fields)))
        dbg.receipt({"stage": "4/13", "width": 262}, "walk 0.45s",
                    {"stage_after": "5/13"}, "success", elapsed=7.8)
        kind, fields = events[-1]
        check(kind == "receipt", f"写出 kind=receipt（实得 {kind}）")
        for k in ("observe", "action", "verify", "result"):
            check(k in fields, f"回执含字段 {k}")
        check(fields.get("result") in RESULT_ENUM,
              f"result 是命名终态（实得 {fields.get('result')!r}）")

        # 长文本/元组要被规整
        events.clear()
        dbg.receipt({"path": "x" * 300}, "a", {"v": (1.234567, 2.0)}, "blocked", trail=list(range(5)))
        _k, f2 = events[-1]
        check(len(str(f2["observe"]["path"])) <= 130, "长字符串被截断（不写爆回执）")
    finally:
        dbg.event = orig_event

    # ---------- ⑤b 通知人 ----------
    import subprocess as _sp

    orig_run = _sp.run
    orig_script = R.NOTIFY_MAIL_SCRIPT
    orig_last = R._notify_last
    tmp = Path(tempfile.mkdtemp(prefix="notify_"))
    calls: list[list[str]] = []
    try:
        # ① 正常发送（桩 subprocess 返回 MAIL_OK）
        R.NOTIFY_MAIL_SCRIPT = str(PROJECT / "tools" / "dbg" / "release_keys.py")  # 只要文件存在即可
        R._notify_last = 0.0

        def fake_run(cmd, **kw):
            # ★ 只统计**发信脚本**的调用：桩住 subprocess.run 会顺手接到别处
            #   （实测控制器初始化会跑一次 `subprocess.run("ver")`，被算成多调用一次）。
            joined = " ".join(str(x) for x in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)
            if "send-text-mail" in joined or "--subject" in joined:
                calls.append(cmd)
            return types.SimpleNamespace(stdout="MAIL_OK", stderr="")

        _sp.run = fake_run
        ok = R._notify_human("测试卡住", "detail here", force=True)
        check(ok is True, f"发送成功时返回 True（实得 {ok}）")
        check(len(calls) == 1, f"调用了一次发信脚本（实得 {len(calls)}）")

        # ② 冷却：10 分钟内再叫不重复发
        calls.clear()
        ok2 = R._notify_human("测试卡住2", "detail2")
        check(ok2 is False, f"冷却期内不发（实得 {ok2}）")
        check(calls == [], f"冷却期没有真正调用（实得 {len(calls)} 次）")

        # ③ 脚本不存在 ⇒ 不抛异常、只留标记
        R._notify_last = 0.0
        R.NOTIFY_MAIL_SCRIPT = str(tmp / "no-such.py")
        try:
            ok3 = R._notify_human("脚本缺失", "x", force=True)
            check(ok3 is False, f"脚本缺失返回 False（实得 {ok3}）")
        except Exception as exc:             # noqa: BLE001
            check(False, f"脚本缺失时抛异常了：{type(exc).__name__}")

        # ④ 标记文件确实写了（先保现场）
        markers = list((PROJECT / "debug" / "blocked").glob("*.json")) if (PROJECT / "debug" / "blocked").is_dir() else []
        check(bool(markers), f"留下现场标记文件（{len(markers)} 个）")
        if markers:
            latest = max(markers, key=lambda p: p.stat().st_mtime)
            data = json.loads(latest.read_text(encoding="utf-8"))
            check("subject" in data and "detail" in data and "stage" in data,
                  f"标记内容完整（{sorted(data)}）")
    finally:
        _sp.run = orig_run
        R.NOTIFY_MAIL_SCRIPT = orig_script
        R._notify_last = orig_last

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（回执字段与命名终态正确；通知人成功/冷却/缺脚本/留标记 均正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
