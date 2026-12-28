# -*- coding: utf-8 -*-
"""画面相似度**监控**（只观测、不控制）—— 2026-12-18 作者。

作者裁决（2026-12-18）：
    「不急着迁移，因为我还不确定目前参数是否会误报或漏报，先作为一种监控手段，
      用来给你监控是否有卡点，等我们多用一段时间再说」

所以这里**不改任何决策/动作**：每步把「本步帧 vs 上一步帧」的相似度算出来，
写进 ``debug/sim_watch.jsonl``（一行一条）并在连续 ``SAME_STREAK_WARN`` 步
「同屏」时打一条 ``[监控]`` 开头的 warning —— 人/Agent 看这个就知道有没有卡点。

判据全部复用 ``frame_sim``（工程唯一入口），阈值也用它的
（``mean_abs <= 10 且 ncc >= 0.90``）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from sr_od.app.div_uni.m7a_compat import log
from sr_od.app.div_uni.m7a_port import frame_sim

#: 连续这么多步「画面没变」⇒ 打一条 [监控] warning（**只是提醒，不影响流程**）
SAME_STREAK_WARN = 5

#: 监控记录（JSONL）—— 与 evidence 的帧目录同层，方便按时间/序号对照
_WATCH_FILE = Path(__file__).resolve().parents[6] / "debug" / "sim_watch.jsonl"

#: 仅存「上一步」的签名 + 连续同屏计数（模块级；每个进程一份）
_STATE: dict = {"sig": None, "streak": 0, "seq": 0, "warned": 0}


def reset_state() -> None:
    """清掉上一帧（测试/换局时用）。"""
    _STATE.update(sig=None, streak=0, seq=0, warned=0)


def observe(frame, flow_seq: int = 0, tag: str = "") -> dict:
    """记录一次「本步帧」的相似度；返回记录 dict（写不进去也不影响调用方）。

    :param frame: 本步的帧（BGR，``_frame_grab()`` 给的）
    :param flow_seq: flow 步骤号（与日志 ``flow#N`` 一致）
    :param tag: 备注（比如 kind）
    """
    if frame is None:
        return {}
    try:
        sig = frame_sim.signature(frame)
    except Exception as exc:                          # noqa: BLE001
        log.debug("frame_watch 算签名失败：%s", exc)
        return {}
    prev = _STATE["sig"]
    _STATE["sig"] = sig
    _STATE["seq"] += 1
    rec = {"t": time.strftime("%H:%M:%S"), "seq": _STATE["seq"], "flow_seq": int(flow_seq or 0)}
    if tag:
        rec["tag"] = tag
    if prev is None:
        rec.update(same=False, mean_abs=None, ncc=None, streak=0)
    else:
        try:
            cmp = frame_sim.compare(prev, sig)
        except Exception as exc:                      # noqa: BLE001
            log.debug("frame_watch 比较失败：%s", exc)
            return {}
        same = bool(cmp["mean_abs"] <= frame_sim.SAME_MEAN_ABS_MAX
                    and cmp["ncc"] >= frame_sim.SAME_NCC_MIN)
        _STATE["streak"] = _STATE["streak"] + 1 if same else 0
        rec.update(same=same, mean_abs=round(cmp["mean_abs"], 2), ncc=round(cmp["ncc"], 3),
                   streak=_STATE["streak"])
        if same and _STATE["streak"] >= SAME_STREAK_WARN and _STATE["streak"] % SAME_STREAK_WARN == 0:
            _STATE["warned"] += 1
            log.warning("[监控] 画面连续 %d 次观测没变（frame_sim: mean_abs=%.2f ncc=%.3f）"
                        "—— 可能是卡点（仅监控，不干预流程；含 step 内动作级的观测）",
                        _STATE["streak"], cmp["mean_abs"], cmp["ncc"])
    try:
        _WATCH_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _WATCH_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as exc:                          # noqa: BLE001
        log.debug("frame_watch 写 jsonl 失败：%s", exc)
    return rec


def recent(n: int = 30, path=None) -> list:
    """读最近 n 条监控记录（给监控/报告用；读不到返回 []）。"""
    p = Path(path) if path else _WATCH_FILE
    if not p.is_file():
        return []
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:                                  # noqa: BLE001
        return []
    out = []
    for ln in lines[-int(n):]:
        try:
            out.append(json.loads(ln))
        except Exception:                              # noqa: BLE001
            continue
    return out
