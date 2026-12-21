#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""独立「画面不动」监控（只读，不改流程）—— 2026-12-21 作者要求「都做吧」。

作者问题：「你目前是如何监控的，是用另外的监控脚本自动识别图片相对于上一帧的变化，
如果连续 X 秒没有变化则汇报给 agent 也就是你吗」
⇒ 之前没有这种独立监控（只有我手动轮询日志）。本脚本补上**落地端**：

  · 每 ``--interval`` 秒抓一帧（`frame_source.grab4k()`），与上一帧用 ``frame_sim``
    （工程唯一入口）比较；判据/阈值直接用 ``frame_sim`` 的（mean_abs ≤ 10 且 ncc ≥ 0.90 = 同屏）；
  · **连续 ``--same-seconds`` 秒「同屏」** ⇒ 写 ``debug/watch_alert.txt``（最近一次告警：
    时间、持续秒数、相似度）并向 stdout 打 ``[监控] …``；再次告警有冷却（默认 same-seconds）；
  · ``--mail``：告警时顺带调 ``runner._notify_human`` 发一封纯文本邮件（best effort，失败不影响运行）。

★ 2026-12-21（作者「改吧」）：①默认 ``--same-seconds`` 120 → **75**（run43 实机：卡住时最长同屏 114 s，
  120 差 6 秒不告警；75 能提前约 40 s）；②**只在 run_continuous 活着时才告警**（看 %TEMP%/cont_run*.log
  的修改时间，``--run-active-seconds`` 默认 60）—— run 结束/没跑时画面当然不动，不再冤报；
  ③告警里带 run 日志末行，便于定位。``--no-run-gate`` 可关掉这道闸。

**它不能"叫醒 agent"**（DSH 没有外部唤醒入口）—— 它是给人/给 agent 轮询时看的一份落地文件
（+ 可选邮件）。用法::

    python tools/dbg/watch_screen.py                       # 一直跑（Ctrl-C 停）
    python tools/dbg/watch_screen.py --minutes 120         # 最多 2 小时（与 run_continuous 同长）
    python tools/dbg/watch_screen.py --interval 2 --same-seconds 120
"""
from __future__ import annotations

import argparse
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(_REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(_REPO, "src"))


def is_same(cmp: dict) -> bool:
    """两个签名是否「同屏」——判据复用 `frame_sim` 的阈值（唯一入口）。"""
    from sr_od.app.div_uni.m7a_port import frame_sim

    return (float(cmp["mean_abs"]) <= frame_sim.SAME_MEAN_ABS_MAX
            and float(cmp["ncc"]) >= frame_sim.SAME_NCC_MIN)


def _newest_run_log():
    """%TEMP% 下最新的 cont_run*.log（run_continuous 的输出）；没有 → None。"""
    import glob

    cands = glob.glob(os.path.join(os.environ.get("TEMP", ""), "cont_run*.log"))
    if not cands:
        return None
    try:
        return max(cands, key=os.path.getmtime)
    except Exception:  # noqa: BLE001
        return None


def _run_active(within_s: float):
    """run_continuous 是否还在写日志 → (active, 日志路径, 多少秒前改的)。"""
    p = _newest_run_log()
    if not p:
        return False, None, None
    try:
        age = time.time() - os.path.getmtime(p)
    except Exception:  # noqa: BLE001
        return False, None, None
    return age <= within_s, p, age


def _last_line(path: str) -> str:
    """取日志文件最后一条非空行（只读尾部 4KB）。"""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 4096))
            data = fh.read().decode("utf-8", errors="replace")
        lines = [l for l in data.splitlines() if l.strip()]
        return lines[-1][:220] if lines else ""
    except Exception:  # noqa: BLE001
        return ""


def _write_alert(path: str, text: str) -> None:
    try:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text.rstrip("\n") + "\n")
    except Exception as exc:  # noqa: BLE001
        print("[监控] 写告警文件失败：%s" % exc, flush=True)


def main(argv=None) -> int:
    from sr_od.app.div_uni.m7a_port import frame_sim, frame_source

    ap = argparse.ArgumentParser(description="画面不动监控（只读）：连续 N 秒同屏 → 告警文件")
    ap.add_argument("--interval", type=float, default=2.0, help="抓帧间隔秒（默认 2）")
    ap.add_argument("--same-seconds", type=float, default=75.0, help="连续同屏多少秒后告警（默认 75）")
    ap.add_argument("--run-active-seconds", type=float, default=60.0,
                    help="run 日志最近多少秒内还有写入才算 run 在跑（默认 60）")
    ap.add_argument("--no-run-gate", action="store_true", help="关掉「run 不在就不告警」这道闸")
    ap.add_argument("--minutes", type=float, default=0.0, help="最多跑多少分钟（0=不限）")
    ap.add_argument("--alert-file", default=os.path.join(_REPO, "debug", "watch_alert.txt"))
    ap.add_argument("--mail", action="store_true", help="告警时调 runner._notify_human（best effort）")
    a = ap.parse_args(argv)

    t_start = time.monotonic()
    deadline = t_start + a.minutes * 60.0 if a.minutes and a.minutes > 0 else 0.0
    prev = None
    same_since = None
    next_alert_at = 0.0
    alerts = 0
    frames = 0
    skip_noted = False
    last_cmp = None
    _ra, _rp0, _ = _run_active(a.run_active_seconds)
    print("[监控] 开始：interval=%.1fs same_seconds=%.0fs alert=%s run_gate=%s(run在跑=%s)"
          % (a.interval, a.same_seconds, a.alert_file,
             "off" if a.no_run_gate else "on", _ra), flush=True)
    try:
        while True:
            now = time.monotonic()
            if deadline and now >= deadline:
                break
            img = frame_source.grab4k()
            if img is None:
                time.sleep(a.interval)
                continue
            frames += 1
            try:
                sig = frame_sim.signature(img)
                cmp = frame_sim.compare(prev, sig) if prev is not None else None
            except Exception as exc:  # noqa: BLE001
                print("[监控] 算签名失败：%s" % exc, flush=True)
                time.sleep(a.interval)
                continue
            if cmp is not None and is_same(cmp):
                last_cmp = cmp
                if same_since is None:
                    same_since = now
                dur = now - same_since
                if dur >= a.same_seconds and now >= next_alert_at:
                    _active = True
                    _rp = None
                    _age = None
                    if not a.no_run_gate:
                        _active, _rp, _age = _run_active(a.run_active_seconds)
                    if not _active:
                        if not skip_noted:
                            print("[%s] [监控] 画面连续 %.0f 秒没变，但 run 不在（%s）⇒ 不告警"
                                  % (time.strftime("%H:%M:%S"), dur,
                                     ("日志 %.0f 秒前" % _age) if _age is not None
                                     else "没找到 cont_run*.log"), flush=True)
                            skip_noted = True
                        next_alert_at = now + 30.0
                    else:
                        skip_noted = False
                        alerts += 1
                        next_alert_at = now + max(a.same_seconds, 30.0)
                        msg = ("[监控] 画面连续 %.0f 秒没变（mean_abs=%.2f ncc=%.3f）—— 可能卡住"
                               % (dur, cmp["mean_abs"], cmp["ncc"]))
                        if _rp:
                            msg += "｜run(%s) 末行: %s" % (os.path.basename(_rp), _last_line(_rp))
                        print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)
                        _write_alert(a.alert_file, "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
                        if a.mail:
                            try:
                                from sr_od.app.div_uni.m7a_port import runner as _R

                                _R._notify_human("画面不动 %.0f 秒" % dur, msg)
                            except Exception as exc:  # noqa: BLE001
                                print("[监控] 发邮件失败：%s" % exc, flush=True)
            else:
                if same_since is not None:
                    print("[%s] [监控] 画面变了（同屏 %.0f 秒结束）"
                          % (time.strftime("%H:%M:%S"), now - same_since), flush=True)
                same_since = None
                if cmp is not None:
                    print("[%s] [监控] 变帧 mean_abs=%.2f ncc=%.3f"
                          % (time.strftime("%H:%M:%S"), cmp["mean_abs"], cmp["ncc"]), flush=True)
            prev = sig
            time.sleep(max(0.2, a.interval))
    except KeyboardInterrupt:
        print("[监控] 收到 Ctrl-C，退出", flush=True)
    dur_all = time.monotonic() - t_start
    print("[监控] 结束：跑了 %.0f 秒，%d 帧，%d 次告警%s"
          % (dur_all, frames, alerts,
             ("（最后同屏 mean_abs=%.2f ncc=%.3f）" % (last_cmp["mean_abs"], last_cmp["ncc"]))
             if last_cmp else ""), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
