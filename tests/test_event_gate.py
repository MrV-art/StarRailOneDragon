# -*- coding: utf-8 -*-
"""**事件候选几何闸门用例**（离线）—— 2026-12-02 收敛成单一实现后的版本。

历史：本文件原来测的是 `runner._ev_plausible`（紫色壳时代的后置判据）。
2026-12-02 作者裁定 A「事件检测收敛成一套」：
    检测 = `event_yolo.divergent.onnx`（唯一来源）
    判据 = `event_yolo._geom_ok`（唯一后置闸门）
`_ev_plausible` 已删除（它会用"高必须≥1.5倍宽"这类紫色面板专属假设否掉油画事件）。

现在钉住三条**有实机证据**的约束：
1. 真事件（油画/紫色面板）必须**通过**——油画实测 473x561（AR 0.84、高占屏 26%）
2. 贴边小暗框必须**拒绝**（r99 的 `w56xh102` 假目标）
3. 铺满整屏的误检必须**拒绝**（暂停面板实测 714x1055、高占屏 98%）
4. **不许出现宽度上限**：实测走近同一事件 9 帧，宽 8.6%→17.7% 仍在涨，
   作者指出贴脸会更宽 ⇒ 设宽度上限会误杀（这条用"宽度 40% 仍通过"来钉住）
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _ey():
    from sr_od.app.div_uni.m7a_port import event_yolo

    return event_yolo


#: 4K 帧
W4K, H4K = 3840, 2160


def _box(cx: int, cy: int, w: int, h: int):
    return ((cx - w // 2, cy - h // 2), (cx + w // 2, cy + h // 2))


def test_accepts_oil_painting_box_seen_in_game():
    """实机 0009_082943.jpg：油画事件 678x906（AR 0.75、高占屏 42%）⇒ 必须通过。"""
    g = _ey()._geom_ok
    assert g(_box(1920, 1080, 678, 906), W4K, H4K) is True


def test_accepts_purple_panel_box():
    """紫色事件面板：1920 空间 148x269 ⇒ 4K 296x538（AR 0.55、高占屏 25%）⇒ 必须通过。"""
    g = _ey()._geom_ok
    assert g(_box(1920, 1080, 296, 538), W4K, H4K) is True


def test_rejects_small_dark_edge_box():
    """r99 的假目标 w56xh102（贴左边、极窄）⇒ 必须拒绝。"""
    g = _ey()._geom_ok
    assert g(_box(271, 1080, 56, 102), W4K, H4K) is False


@pytest.mark.parametrize("cx", [40, 3700])
def test_rejects_edge_positions(cx: int):
    """贴左右边缘的框不像立在场地里的事件（作者 2026-11-30 裁定）。"""
    g = _ey()._geom_ok
    assert g(_box(cx, 1080, 300, 420), W4K, H4K) is False


def test_rejects_fullscreen_character_art():
    """暂停面板误检 714x1055（高占屏 98%）⇒ 必须拒绝（`MAX_H_RATIO` 的作用）。"""
    g = _ey()._geom_ok
    assert g(_box(860, 552, 714, 1055), 1920, 1080) is False


def test_no_width_cap_close_up_event():
    """**不许有宽度上限**：宽度 40%、高度 70% 的"贴脸事件"必须仍然通过。"""
    g = _ey()._geom_ok
    box = _box(1920, 1080, int(W4K * 0.40), int(H4K * 0.70))
    assert g(box, W4K, H4K) is True, "贴脸事件被宽度/高度上限误杀了"


def test_removed_plausible_helper():
    """`_ev_plausible` 必须**已删除**（单一实现），防止有人把它加回来形成第二套判据。"""
    from sr_od.app.div_uni.m7a_port import runner

    assert not hasattr(runner, "_ev_plausible"), (
        "`_ev_plausible` 又被加回来了 —— 事件检测必须只有一套判据"
        "（event_yolo._geom_ok）"
    )
