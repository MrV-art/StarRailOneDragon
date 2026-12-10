# -*- coding: utf-8 -*-
"""手动单步素材 → 回归（硬护栏 tools/dbg/path_record_gate.py 的消费端）。

每一帧都是**实机 4K 截图**（2026-12-09/10 单步录制），旁边的 .txt 是当时的整屏 OCR。
断言 `ui_flow.classify()` 对这些文本判出的状态 —— 这样改识别逻辑时会立刻发现退化。

素材来源：debug_shots/path_record/<会话>/（path_recorder.py 单步录制）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(_ROOT / 'src'))

DATA = _HERE / 'data'

CASES = [
    ('20261210-082458_menu.jpg', 'menu'),
    ('20261210-082458_guide.jpg', 'guide'),
    ('20261210-082458_fenxiang.jpg', 'fenxiang'),
    ('20261210-082458_dutab.jpg', 'du_tab'),
    ('20261209-111528_choice.jpg', 'choice'),
    ('20261209-111528_station.jpg', 'station'),
    ('20261209-235936_upgrade.jpg', 'popup_close'),
    ('20261210-150926_choice_bless.jpg', 'choice'),
    ('20261210-221942_station.jpg', 'station'),   # 选择下一站（选卡前）   # 战斗后的「选择祝福」
    ('20261209-235936_pause.jpg', 'pause'),
    ('20261209-235936_inrun.jpg', 'in_run'),
    ('20261209-090401_choice2.jpg', 'choice'),
]


def _flow():
    from sr_od.app.div_uni.m7a_port import ui_flow

    return ui_flow


@pytest.mark.parametrize('frame,expect', CASES, ids=[c[0] for c in CASES])
def test_recorded_frame_classifies_as_expected(frame, expect):
    img = DATA / frame
    txt = DATA / frame.replace('.jpg', '.txt')
    assert img.is_file(), f'缺素材帧：{img}'
    assert txt.is_file(), f'缺 OCR 快照：{txt}'
    text = txt.read_text(encoding='utf-8')
    got = _flow().classify(text)
    assert got == expect, f'{frame}: 期望 {expect}，实际 {got}\n文本={text[:200]}'


def test_pause_frame_never_leads_to_settlement():
    """暂停面板帧里「结束并结算」在场，但任何表/动作都不许点它。"""
    flow = _flow()
    for row in flow.EXIT:
        assert '结束并结算' not in str(row[2]), f'{row[0]} 行动作含「结束并结算」'
    txt = (DATA / '20261209-235936_pause.txt').read_text(encoding='utf-8')
    assert '暂离' in txt and '结束并结算' in txt


def test_stage_line_from_inrun_frame_parses():
    """局内帧的阶段行（两段拼起来）必须可解析 —— 2026-12-10 根因回归。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    txt = (DATA / '20261209-235936_inrun.txt').read_text(encoding='utf-8')
    assert '6/13' in txt
    joined = R._norm_stage_text('(6/13)' + '第二位面-战斗')
    assert R._parse_stage(joined) == ('6', '13', '?', '战斗')
