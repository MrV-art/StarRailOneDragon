# -*- coding: utf-8 -*-
"""拟人化鼠标（WindMouse 式风力+引力轨迹 + 随机等待/按住时长）—— 2026-12-29 作者 B。

背景：合成点击「瞬移 + 固定间隔」在星铁选择页上间歇性被吞（同点连点多次无效、过几分钟又生效；
      真鼠标点同一处没问题）⇒ 作者拍板 B：改成拟人化。
参考（公开描述）：Ben Land《WindMouse, an algorithm for generating human-like mouse motion》(2021-04)
      https://ben.land/post/2021/04/25/windmouse-human-mouse-movement/
      同类成熟库：HumanCursor / WindMouse(pip) / PyClick。
本文件锁定 `frame_ops._human_move_path` 的行为（纯函数，可注入随机源）。
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _path():
    from sr_od.app.div_uni.m7a_compat import frame_ops as F
    return F._human_move_path


def test_path_ends_exactly_at_target():
    fn = _path()
    for (x0, y0, x1, y1) in [(964, 839, 3380, 1912), (100, 100, 110, 105), (500, 500, 501, 500)]:
        pts = fn(x0, y0, x1, y1, rng=random.Random(1))
        assert pts, "空轨迹"
        assert pts[-1][0] == x1 and pts[-1][1] == y1, f"最后一点必须精确落目标，实际 {pts[-1]}"


def test_path_is_curved_multi_step_with_varied_timing():
    fn = _path()
    pts = fn(964, 839, 3380, 1912, rng=random.Random(7))
    assert len(pts) >= 25, f"长距离应是多步轨迹（实际 {len(pts)} 步）"
    # 不可能是直线（若所有点共线，叉积全 0）
    straight = True
    for i in range(1, len(pts) - 1):
        ax, ay = pts[i][0] - pts[0][0], pts[i][1] - pts[0][1]
        bx, by = pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]
        if abs(ax * by - ay * bx) > 50 * math.hypot(bx, by):
            straight = False
            break
    assert not straight, "轨迹应是曲线（有横向偏移），不能是直线"
    dts = [p[2] for p in pts]
    assert min(dts) >= 0.004 and max(dts) <= 0.013, f"步间隔应随机落在 5~12ms 档：{min(dts)}~{max(dts)}"
    assert len(set(round(d, 4) for d in dts)) > 3, "步间隔要有随机性"


def test_path_stays_near_the_straight_segment():
    fn = _path()
    x0, y0, x1, y1 = 964, 839, 3380, 1912
    pts = fn(x0, y0, x1, y1, rng=random.Random(11))
    dist = math.hypot(x1 - x0, y1 - y0)
    lim = 0.35 * dist + 40
    for px, py, _dt in pts:
        d = math.dist((px, py), (x1, y1))
        assert d <= dist + lim, f"偏离太远：点 {(px, py)} 距目标 {d:.0f}（路程 {dist:.0f}）"


def test_path_total_duration_reasonable():
    fn = _path()
    pts = fn(964, 839, 3380, 1912, rng=random.Random(3))
    total = sum(p[2] for p in pts)
    assert 0.3 <= total <= 2.5, f"2650px 的拟人移动总时长应 0.3~2.5s（实际 {total:.2f}s）"


def test_path_seeded_deterministic_and_unseeded_varies():
    fn = _path()
    a = fn(100, 100, 900, 700, rng=random.Random(5))
    b = fn(100, 100, 900, 700, rng=random.Random(5))
    assert a == b, "同一随机源应可复现"
    c = fn(100, 100, 900, 700, rng=random.Random(6))
    assert a != c, "不同随机源轨迹应不同"


def test_path_tiny_move_is_single_step():
    fn = _path()
    pts = fn(500, 500, 500, 500, rng=random.Random(2))
    assert len(pts) == 1 and pts[0][:2] == (500, 500)


def test_click_phys_uses_human_path_and_jittered_timing_source():
    """源码守卫：click_phys 必须走 `_human_move_path` 且等待/按住时长带随机抖动。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_compat/frame_ops.py").read_text(encoding="utf-8")
    i = src.index("def click_phys(")
    seg = src[i:]   # ★ 2026-12-29：函数变长，固定窗口不够
    assert "_human_move_path(" in seg
    assert "random.Random()" in seg
    assert "rng.uniform(0.75, 1.25)" in seg and "rng.uniform(0.8, 1.2)" in seg
    assert "rng.uniform(0.04, 0.09)" in seg
    assert "hold=hold" in seg
