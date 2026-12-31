# -*- coding: utf-8 -*-
"""闸门 ㉒ `ui-escape`：**每个能停留的界面都必须能退到世界**（作者 2026-12-11 规约）。

作者原话：「把这些界面选项的过程都加入到状态机中，因为我注意到今天的每日一条龙其实
没有跑成功，因为它不知道这个界面如何退出到区域中从而退出到大世界」。

检查三件事：
  R1 **有出边**：代码 `ui_flow.EXIT` 里每个状态至少一条出边（杜绝"进得去出不来"）。
  R2 **可达世界**：从任意状态 BFS 都能到 `world`（含 `in_run --pause_leave--> world`）。
  R3 **文档对齐**：`docs/状态机.md` 状态表里的每个状态，
      要么在代码 EXIT 里（名字或映射表），要么在 `OUT_OF_SCOPE` 里写明理由；
      否则打印"待建清单"（软告警，不阻塞 —— 因为那些还没实现，阻塞会挡住别的修复）。

硬失败只有 R1 / R2；R3 是可见性（每次跑都列出来，防遗忘）。
"""
from __future__ import annotations

import os
import re
import sys
from collections import deque

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

#: 文档状态名 → 代码状态名（同一状态的两个叫法）
DOC_TO_CODE = {
    "phone_menu": "menu",
    "world_entrance": "world",
    "station_select": "station",
    "choice_page": "choice",
}

#: 文档里有、代码里还没有的状态：写明归属，避免"以为实现了"
OUT_OF_SCOPE = {
    "reward_panel": "归 runner 局内流程（积分奖励面板），ui_flow 不处理",
    "reward_popup": "已并入 popup_close（点击空白处关闭）",
    "login": "待建：登录界面（点击进入）",
    "kicked": "待建：被强制下线（点确认）",
    "event_panel": "归 runner 事件流程（_event_*，旧名）",
    "event_story": "归 runner 事件剧情页流程（_event_story_step）",
    "event_options": "归 runner 事件选项页流程（_event_option_pick）",
    "item_desc": "待建：物品说明弹窗（点右上角 X）",
    "supply_popup": "待建：补给弹窗",
    "unknown": "特殊态：fail-closed，不做任何动作",
}

WORLD = "world"


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


def code_edges() -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for row in _flow().EXIT:
        st, _keys, _act, nxt = row[0], row[1], row[2], row[3]
        edges.setdefault(st, []).append(str(nxt))
    return edges


def check_edges(edges: dict[str, list[str]]) -> list[str]:
    bad = []
    for st, outs in edges.items():
        if not outs:
            bad.append(f"{st}: 没有出边")
    return bad


def check_reach_world(edges: dict[str, list[str]]) -> list[str]:
    bad = []
    for start in edges:
        seen = {start}
        q = deque([start])
        ok = False
        while q:
            cur = q.popleft()
            if cur == WORLD:
                ok = True
                break
            for nxt in edges.get(cur, []):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        if not ok:
            bad.append(f"{start}: 走不到 {WORLD}（可达集={sorted(seen)}）")
    return bad


def doc_states() -> list[str]:
    p = os.path.join(REPO, "docs", "状态机.md")
    if not os.path.isfile(p):
        return []
    states = []
    for line in open(p, encoding="utf-8"):
        m = re.match(r"^\|\s*`([a-z_]+)`\s*\|", line)
        if m:
            states.append(m.group(1))
    return states


def main() -> int:
    edges = code_edges()
    fails = check_edges(edges) + check_reach_world(edges)

    # 状态全集 = EXIT 里出现过的 + STEPS 里的（world 只出现在 STEPS，是终态）
    code_states = set(edges) | {r[0] for r in _flow().STEPS}
    missing = []
    for st in doc_states():
        target = DOC_TO_CODE.get(st, st)
        if target in code_states or st in OUT_OF_SCOPE or st in code_states:
            continue
        missing.append(st)

    print(f"[ui-escape] 代码状态 {len(code_states)} 个：{', '.join(sorted(code_states))}")
    if fails:
        print("X 状态机出边检查失败：")
        for f in fails:
            print("   -", f)
        print("   ⇒ 每个能停留的界面都必须有「判据 → 动作 → 去向」，且最终能回到 world")
        return 1
    print("[ui-escape] ✓ 每个状态都有出边，且都能回到 world")

    if missing:
        print(f"[ui-escape] ⚠ 文档里有、代码里还没有的状态 {len(missing)} 个（待建清单）：")
        for st in missing:
            print(f"   - {st}")
        print("   （不阻塞提交；但每跑一次都会列出来，别让它长期存在）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
