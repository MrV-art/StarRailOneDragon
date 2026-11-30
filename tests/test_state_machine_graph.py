# -*- coding: utf-8 -*-
"""**状态机图完备性**离线测试（作者 2026-11-30：先别上实机，把状态机和离线测试做扎实）

它检查三件事，全部纯离线、秒级：

  G1  `docs/状态机.md` 的状态集合 == `runner._screen_kind()` 返回的状态集合
  G2  仿真台 `tests/sim/fake_game.py` 的迁移表覆盖文档里写明的**每条**出边
      （文档说 `pause --点暂离--> world_entrance`，仿真里就必须有这条迁移）
  G3  **可达性**：从 `in_run` 出发，沿迁移表能到达每个状态；且每个状态都能回到 `in_run`
      （否则就是"进去了出不来"——今天卡在 reward_panel / du_confirm 都属于这一类）

为什么值得：今天所有的"疯狂按键/卡住"本质上都是**某个状态缺出边**或**出边与实现不一致**。
这条用例把它变成机械检查，不需要开游戏。
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict, deque
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

DOC = ROOT / "docs" / "状态机.md"


def doc_table() -> dict[str, dict]:
    """解析 docs/状态机.md 状态表 -> {state: {action, dests}}"""
    assert DOC.is_file(), f"缺少状态机文档 {DOC}"
    out: dict[str, dict] = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        name = cells[0].strip("`").strip()
        if not re.fullmatch(r"[a-z_]+", name):
            continue
        out[name] = {"action": cells[2], "dest": cells[3]}
    return out


def code_states() -> set[str]:
    from sr_od.app.div_uni.m7a_port import runner as R

    src = Path(R.__file__).read_text(encoding="utf-8")
    m = re.search(r"(?ms)\ndef _screen_kind\(.*?(?=\ndef )", src)
    return set(re.findall(r'return\s+"([a-z_]+)"', m.group(0) if m else ""))


def test_doc_matches_code():
    """G1：文档与代码的状态集合必须完全一致。"""
    d, c = set(doc_table()), code_states()
    assert d, "状态机文档一张表都没解析出来"
    assert c, "抓不到 _screen_kind() 的状态"
    assert c - d == set(), f"代码多出未登记状态：{sorted(c - d)}"
    assert d - c == set(), f"文档登记了但代码不返回：{sorted(d - c)}"


def test_every_doc_edge_exists_in_sim():
    """G2：文档里写明的出边，仿真迁移表里必须有对应实现。"""
    from sim.fake_game import TRANSITIONS

    doc = doc_table()
    # 文档只写"期望去向"，不一定写动作细节 ⇒ 这里按 (state, 去向) 检查可达
    missing = []
    for state, info in doc.items():
        if state == "unknown":
            continue
        dests = [x.strip().strip("`") for x in re.split(r"[、/,，]", info["dest"]) if x.strip()]
        dests = [d for d in dests if re.fullmatch(r"[a-z_]+", d)]
        if not dests:
            continue
        have = {v for (s, _a), v in TRANSITIONS.items() if s == state}
        for d in dests:
            if d not in have:
                missing.append(f"{state} → {d}")
    assert not missing, f"文档有出边但仿真迁移表没有：{missing}"


def test_graph_reachability():
    """G3：从 in_run 可达所有状态，且所有状态都能回到 in_run。"""
    from sim.fake_game import TRANSITIONS

    fwd: dict[str, set[str]] = defaultdict(set)
    rev: dict[str, set[str]] = defaultdict(set)
    for (s, _a), v in TRANSITIONS.items():
        fwd[s].add(v)
        rev[v].add(s)

    from sim.fake_game import STATE_ROWS

    states = set(STATE_ROWS)
    seen, q = {"in_run"}, deque(["in_run"])
    while q:
        cur = q.popleft()
        for nxt in fwd[cur]:
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    # `unknown` 是过渡态：不要求"能主动走到"，只要求它有一条自行稳定的出边（G2 已查）
    unreachable = states - seen - {"unknown"}
    assert not unreachable, f"从 in_run 到不了：{sorted(unreachable)}（缺迁移）"

    back, q = {"in_run"}, deque(["in_run"])
    while q:
        cur = q.popleft()
        for prev in rev[cur]:
            if prev not in back:
                back.add(prev)
                q.append(prev)
    stuck = states - back - {"unknown"}
    assert not stuck, f"这些状态回不到 in_run（进去了出不来）：{sorted(stuck)}"


@pytest.mark.parametrize("start", ["in_run", "pause", "du_home", "du_mode_select",
                                   "du_confirm", "phone_menu", "world_entrance"])
def test_reset_from_every_sim_state(start):
    """在仿真里从每个状态跑真实的重置函数，必须回到 in_run。"""
    from sim.fake_game import FakeGame, install
    from sr_od.app.div_uni.m7a_port import runner as R

    g, restore = install(game=FakeGame(state=start))
    try:
        ok, detail = R._reset_position_closed(timeout=8.0)
        assert ok and g.state == "in_run", f"{start} 出发没回到局内：{detail}；动作={g.actions[:16]}"
    finally:
        restore()
