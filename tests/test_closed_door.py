# -*- coding: utf-8 -*-
"""闭眼（Zzz）随意门识别 —— 2026-12-18 3/13 铸造 实机事故。

现象（run38 18:50~19:16，26 分钟死循环）：
    铸造区的随意门是**闭眼**（Zzz，因为本区事件没做完）；
    `_pink_door_box` 拿**睁眼**门的 5 档模板校核 → 只有 0.414 < 0.50 ⇒ `不是门`（None）
    ⇒ `_door_lock_state` 返回 (None, None) ⇒ 流程看到 门态=unknown ⇒
    盲走 6 步 → SEARCH 转 2 圈 → 找不到门 → 重置 → 入口链 52s → 回到同一处 → 循环。

修：`_door_template_paths()` 增加 `door_4k_closed.png`
    （`tests/data/closed_door_4k.jpg` 里粉门本体 440x504 @1025,550 裁出）。
    验证：该帧 `_find_door_by_templates` → 0.98（闭眼模板）；63 帧抽检其它模板最高 0.46(<0.50)；
    `_door_lock_state` → `closed`。

本文件只断言「**认得出 = 闭眼门**」；闭眼后该走什么策略（去交互造物调试台/事件）另行讨论。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

DATA = ROOT / "tests" / "data"


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _img(name):
    cv2 = pytest.importorskip("cv2")
    p = DATA / name
    assert p.is_file(), f"缺 fixture：{p}"
    img = cv2.imdecode(__import__("numpy").fromfile(str(p), dtype="uint8"), cv2.IMREAD_COLOR)
    assert img is not None
    return img


def test_closed_template_registered():
    R = _R()
    names = [p.name for p in R._door_template_paths()]
    assert "door_4k_closed.png" in names, "闭眼门模板必须在门模板清单里"


def test_closed_door_is_recognized_as_door():
    R = _R()
    img = _img("closed_door_4k.jpg")
    box, sc, name = R._find_door_by_templates(bgr=img)
    assert name == "door_4k_closed.png", f"命中的模板应是闭眼模板，实际 {name!r}（{sc:.3f}）"
    assert sc >= 0.9, f"闭眼门命中分过低：{sc:.3f}"
    assert box is not None
    (x1, y1), (x2, y2) = box
    assert abs(x1 - 1025) <= 40 and abs(y1 - 550) <= 40, f"门框位置偏了：{box}"
    assert abs((x2 - x1) - 440) <= 40 and abs((y2 - y1) - 504) <= 40, f"门框尺寸偏了：{box}"


def test_door_lock_state_says_closed():
    R = _R()
    img = _img("closed_door_4k.jpg")
    state, box = R._door_lock_state(bgr=img)
    assert state == "closed", f"Zzz 闭眼门应判 closed，实际 {state!r}"
    assert box is not None


def test_no_false_positive_closed_on_non_door_frame():
    """非门画面（选择下一站 转化 单卡页）不能判成闭眼门。"""
    R = _R()
    img = _img("station_select_zhuanhua.jpg")
    state, _box = R._door_lock_state(bgr=img)
    assert state != "closed", "非门画面被误判成闭眼门（假阳性）"


def test_near_closed_template_registered():
    R = _R()
    names = [p.name for p in R._door_template_paths()]
    assert "door_4k_closed_near.png" in names, "近距闭眼门模板必须在门模板清单里（run39 门 1361x1685）"


def test_near_closed_door_recognized_and_closed():
    """近距闭眼门：人贴在门前，几何闭眼判据被角色挡住 → 用闭眼模板名兜底判 closed。"""
    R = _R()
    img = _img("closed_door_near_4k.jpg")
    box, sc, name = R._find_door_by_templates(bgr=img)
    assert name == "door_4k_closed_near.png", f"应命中近距闭眼模板，实际 {name!r}（{sc:.3f}）"
    assert sc >= 0.9, f"近距闭眼门命中分过低：{sc:.3f}"
    state, bx = R._door_lock_state(bgr=img)
    assert state == "closed", f"近距闭眼门应判 closed，实际 {state!r}"
    assert bx is not None


def test_blind_walk_recheck_treats_only_open_as_open():
    """`_door_lock_state` 返回 "open"/"closed"/None —— "closed" 也 truthy；盲走复查只许认 open。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    assert 'if _open2 == "open" and _box2' in src, '盲走复查必须 `_open2 == "open"`（closed 不能当睁眼）'
