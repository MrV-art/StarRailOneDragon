# -*- coding: utf-8 -*-
"""金标轨迹 / 判据互斥 / 文档↔代码一致性，三条流程护栏。

由来（2026-12-07 深夜，作者质问"昨天不是告诉你要点差分宇宙了吗"）：
我昨天把人工路径记进了 ``docs/状态机.md``，但实现里用「屏幕特征」重写状态时，
把「点差分宇宙」和「点前往参与」两步**合并成一步**（因为未选中时「前往参与」三个字
就已经在列表行里）。而当时的回归测试只断言"这一帧属于哪个状态"，不检查**顺序**，
标注和实现又是同一个人写的同一个错误 ⇒ 21 帧全绿，实机却少点了一步。

本文件用三条机制堵住这类错误：

1. **金标轨迹**（``test_golden_trace_order``）：按录制**时间顺序**断言状态序列，
   并检查相邻两状态在表里**真的有出边** —— 少/多一步立刻红；
2. **判据互斥**（``test_rows_keys_disjoint``）：同一张表里，同一串判据文字**不许出现两次**
   （今天的根源就是「前往参与」既是"未选"又是"已选"的标志）；
3. **文档↔代码一致**（``test_docs_table_matches_code``）：解析 ``docs/状态机.md`` §3.4 的
   两张表，逐行比对状态名与出边 —— 防止"文档写了 6 步、代码只做 5 步"。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

TRACE = _HERE / "data" / "ui_flow_trace.jsonl"
DOCS = _ROOT / "docs" / "状态机.md"

#: 文档里的状态名 → 代码里的状态名（历史叫法不同，只做归一化，不隐藏差异）
_DOC_NAME_MAP = {"phone_menu": "menu", "home": "du_home"}


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def _trace() -> list[dict]:
    if not TRACE.is_file():
        pytest.skip(f"缺金标轨迹：{TRACE}")
    return [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# 1. 金标轨迹
# ---------------------------------------------------------------------------
def test_golden_trace_order():
    """按录制顺序 classify，必须逐项等于人工标注（顺序错了就红）。"""
    trace = _trace()
    got = [_flow().classify(f["texts"]) for f in trace]
    want = [f["expected"] for f in trace]
    assert got == want, "状态序列对不上：\n" + "\n".join(
        f"  {f['ts']}: 期望={w} 实际={g}" for f, w, g in zip(trace, want, got) if w != g)


def test_golden_trace_entry_transitions_exist():
    """进场段（world → … → du_home）的每一对相邻状态，STEPS 里必须有对应出边。"""
    flow = _flow()
    trace = _trace()
    states = [f["expected"] for f in trace]
    # 取第一段 world…du_home
    try:
        i0 = states.index("world")
        i1 = states.index("du_home", i0)
    except ValueError:                                   # pragma: no cover
        pytest.skip("轨迹里没有完整的 world→du_home 段")
    edges = {(row[0], row[3]) for row in flow.STEPS}
    missing = [(a, b) for a, b in zip(states[i0:i1], states[i0 + 1:i1 + 1]) if (a, b) not in edges]
    assert not missing, f"这些相邻跳转在 STEPS 里没有出边：{missing}"


def test_golden_trace_exit_transitions_exist():
    """退场段：局内/暂停/大厅 → world 必须有出边。"""
    flow = _flow()
    edges = {(row[0], row[3]) for row in flow.EXIT}
    for state in ("in_run", "pause", "du_home", "du_tab", "fenxiang", "guide", "menu"):
        assert (state, "world") in edges, f"EXIT 缺 {state} → world 的出边"


# ---------------------------------------------------------------------------
# 2. 判据互斥
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("table_name", ["STEPS", "EXIT"])
def test_rows_keys_disjoint(table_name):
    """同一张表里，同一串判据文字只许出现一次（否则一个画面能被判成两个状态）。"""
    flow = _flow()
    table = getattr(flow, table_name)
    owner: dict[str, str] = {}
    dup = []
    for state, keys, _action, _nxt in table:
        for key in keys:
            if key in owner and owner[key] != state:
                dup.append(f"{key!r}: {owner[key]} 与 {state}")
            owner[key] = state
    assert not dup, f"{table_name} 里判据文字重复：{dup}"


# ---------------------------------------------------------------------------
# 3. 文档 ↔ 代码
# ---------------------------------------------------------------------------
def _parse_doc_table(section_marker: str) -> list[tuple[str, str]]:
    """解析 §3.4 里指定小节的 markdown 表，返回 [(状态, 下一状态)]。"""
    if not DOCS.is_file():
        pytest.skip(f"缺文档：{DOCS}")
    text = DOCS.read_text(encoding="utf-8")
    start = text.find(section_marker)
    if start < 0:
        pytest.skip(f"文档里没有小节：{section_marker}")
    # 取小节到下一个二级标题
    nxt = text.find("\n## ", start + len(section_marker))
    block = text[start:nxt if nxt > 0 else len(text)]
    rows: list[tuple[str, str]] = []
    for line in block.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or cells[0] in ("#", "---"):
            continue
        # ★ 2026-12-14：允许小数编号（7.5）—— 插入新行时不必给整张表重新编号，
        #   顺序仍然照文档书写顺序逐行比对。
        if not re.fullmatch(r"\d+(?:\.\d+)?", cells[0]):
            continue
        state = _DOC_NAME_MAP.get(cells[1].strip("` "), cells[1].strip("` "))
        nxt_state = _DOC_NAME_MAP.get(cells[4].strip("` "), cells[4].strip("` "))
        rows.append((state, nxt_state))
    return rows


def test_docs_table_matches_code():
    """文档 §3.4 的两张表必须与代码里的 STEPS / EXIT 一致（顺序、行数、出边）。"""
    flow = _flow()
    for marker, code_table in (("## STEPS：进场表", flow.STEPS), ("## EXIT：退场表", flow.EXIT)):
        doc_rows = _parse_doc_table(marker)
        code_rows = [(row[0], row[3]) for row in code_table]
        assert doc_rows == code_rows, (
            f"{marker} 与代码不一致：\n  文档={doc_rows}\n  代码={code_rows}\n"
            "（改表必须同步改 docs/状态机.md）")


def test_choice_page_path():
    """选择页（奇物/祝福/方程/惊世奇迹）→ 选卡+确认 → 回到区域。

    作者 2026-12-09 要求：这屏一路点下去就能回区域、再回大事件，
    所以要作为「从任意状态都能跑一条龙」的退场路径登记进 EXIT。
    """
    flow = _flow()
    edges = {(row[0], row[3]) for row in flow.EXIT}
    # ★ 2026-12-10 实机修正：不是 choice→in_run 一步，而是三段
    #   choice →(选卡+确认) station →(按 station_policy 选站点+确定) upgrade →(点空白) in_run
    assert ("choice", "station") in edges, "EXIT 缺 choice → station（选卡+确认后进站点卡页）"
    assert ("station", "popup_close") in edges, "EXIT 缺 station → upgrade（站点卡确定后可能弹升级）"
    assert ("popup_close", "in_run") in edges, "EXIT 缺 upgrade → in_run（关闭升级提示后回区域）"
    # 选择页/站点页**不许用 ESC**：ESC 只关弹窗，会卡在"白选"
    want_act = {"choice": "pick_choice", "station": "pick_station", "popup_close": "click_blank"}
    for state, _keys, action, _nxt in flow.EXIT:
        if state in want_act:
            assert action[0] == want_act[state], f"{state} 行动作应为 {want_act[state]}，实际 {action[0]}"


def test_choice_state_recognized_from_titles():
    """选择页标题能被认成 choice 状态（用 choice.CHOICE_TITLES 的原文）。"""
    flow = _flow()
    from sr_od.app.div_uni.m7a_port import choice as CH

    for title in CH.CHOICE_TITLES:
        got = flow.classify(f"UID:100004014|{title}|确认")
        assert got == "choice", f"标题「{title}」被判成 {got}"


def test_station_and_upgrade_classified():
    """站点卡页与升级提示必须各自认得出（否则退场链断在中间）。"""
    flow = _flow()
    station = "差分宇宙|选择下一站|选择一张站点卡|等级 1|等级 4|战斗|异常|铸造|重抽5|确定"
    upgrade = "站点卡升级|等级 1 » 2|战斗|点击空白处关闭"
    assert flow.classify(station) == "station"
    assert flow.classify(upgrade) == "popup_close"
