# -*- coding: utf-8 -*-
"""动作后验 = **预期下一个节点**（2026-12-16 作者）。

作者原话：「点后复查这种我觉得应该做成我状态机上的预期下一个节点是什么，如果确实跳转到
这个节点就正确，反之则错误」。

实现：`ui_flow.run_table` 动作后用表里第 4 列 `nxt` 当 oracle（此前只比「状态变没变」，
能否定式）。
参考 docs/方案-动作后验-预期下一节点.md（model-based testing oracle / VST / VeriGUI / MAPE-K）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def _seq_observe(seq, tail="B"):
    it = iter(seq)

    def observe():
        try:
            return next(it)
        except StopIteration:
            return tail

    return observe


def test_expected_next_ok():
    """动作后到 `nxt` ⇒ 正常推进到达 done。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), "B"),)
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "B"]),
                               act=lambda a: True, settle=0.0)
    assert ok is True and state == "B"


def test_unexpected_next_is_failure():
    """动作后没到预期节点（跳去了别的状态）⇒ 计数并最终 BLOCKED_UNEXPECTED_<实际>。"""
    flow = _flow()
    # A→B 是预期；实际观测在 A/C 之间来回（C 也是表里有出边的状态 ⇒ 不是 unknown）
    tbl = (("A", ("a",), ("act",), "B"),
           ("C", ("c",), ("act",), "B"))
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "C", "A", "C"], "C"),
                               act=lambda a: True, settle=0.0, max_unknown=2, max_steps=10)
    assert ok is False
    assert state.startswith("BLOCKED_UNEXPECTED_"), state


def test_unknown_is_transition_not_mismatch():
    """过渡帧 unknown 不算「没到」—— 下一轮再观察，最后到预期节点仍算成功。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), "B"),)
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "unknown", "B"]),
                               act=lambda a: True, settle=0.0, max_unknown=2)
    assert ok is True and state == "B"


def test_nxt_tuple_allow_set():
    """`nxt` 可写 tuple（合法允许集）：落到任一都算到。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), ("B", "popup_close")),
           ("popup_close", ("x",), ("act",), "B"))
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "popup_close", "B"]),
                               act=lambda a: True, settle=0.0)
    assert ok is True and state == "B"


def test_no_effect_still_reports_no_effect():
    """状态没变仍报 BLOCKED_NO_EFFECT（不被「预期节点」抢走）。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), "B"),)
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=lambda: "A",
                               act=lambda a: True, settle=0.0, max_unknown=3)
    assert ok is False
    assert state.startswith("BLOCKED_NO_EFFECT")


def test_log_names_expect_and_got():
    """失败日志必须带「预期=… 实际=…」（可审计；VST 的 verification predicate 形状）。"""
    flow = _flow()
    logs: list[str] = []

    def _log(msg, *args):
        logs.append(msg % args if args else msg)

    tbl = (("A", ("a",), ("act",), "B"),
           ("C", ("c",), ("act",), "B"))
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "C", "A", "C", "A", "C"], "C"),
                               act=lambda a: True, settle=0.0,
                               max_unknown=3, log_fn=_log)
    assert ok is False and state.startswith("BLOCKED_UNEXPECTED_")
    msgs = [m for m in logs if "没到预期节点" in m]
    assert msgs and "预期=B" in msgs[0] and "首读=C" in msgs[0], logs


def test_source_has_postcondition():
    """静态守卫：run_table 里必须有「预期节点」后验（防被改回否定式）。"""
    src = (_ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py").read_text(
        encoding="utf-8")
    i = src.index("def run_table(")
    body = src[i:i + 9000]
    assert "BLOCKED_UNEXPECTED_" in body
    assert "_expect = (nxt,)" in body
    assert "_reread = observe()" in body


def test_mismatch_rereads_once_and_reaches():
    """作者 2026-12-16：「连续 2 次确认意义不大；**失败重读**可以」——
    动作后首读没到预期 ⇒ 重读一次读到预期 ⇒ 视为到达（不按键、不计数）。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), "B"),)
    # 首读 C（误读/过渡），重读 B ⇒ 到达
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "C", "B"]),
                               act=lambda a: True, settle=0.0, max_unknown=2)
    assert ok is True and state == "B"


def test_reread_unknown_is_transition():
    """失败重读读到 unknown ⇒ 过渡帧，不计 off。"""
    flow = _flow()
    tbl = (("A", ("a",), ("act",), "B"),)
    ok, state = flow.run_table(tbl, done=lambda s: s == "B",
                               observe=_seq_observe(["A", "C", "unknown", "B"]),
                               act=lambda a: True, settle=0.0, max_unknown=2)
    assert ok is True and state == "B"
