# -*- coding: utf-8 -*-
"""P1 观测快照：一步一帧一 OCR（2026-12-15 作者：「这些抓帧如果是同一张图的话其实可以合并」）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402

from sr_od.app.div_uni.m7a_port import runner as R  # noqa: E402


def test_step_frame_is_grabbed_once_and_invalidated_by_action(monkeypatch):
    calls = {"n": 0}

    def fake_grab():
        calls["n"] += 1
        return "FRAME%d" % calls["n"]

    monkeypatch.setattr(R, "_frame_grab_uncached", fake_grab)
    R._obs_begin()
    try:
        a = R._frame_grab()
        b = R._frame_grab()
        assert a == b == "FRAME1"
        assert calls["n"] == 1, "一步内只许抓一次帧"
        R._obs_invalidate()          # 发过输入 ⇒ 必须重抓
        c = R._frame_grab()
        assert c == "FRAME2" and calls["n"] == 2
    finally:
        R._obs_end()
    # 步外不缓存（行为与改前一致）
    R._frame_grab()
    assert calls["n"] == 3


def test_ocr_is_computed_once_per_frame(monkeypatch):
    class FakeOCR:
        def __init__(self):
            self.calls = 0

        def recognize(self, img):
            self.calls += 1
            return []

    from sr_od.app.div_uni.m7a_compat import auto as _auto

    fake = FakeOCR()
    monkeypatch.setattr(_auto, "_ocr", fake, raising=False)
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    R._obs_begin()
    try:
        R._OBS["bgr"] = img
        R._ocr_frame_norm(img)
        R._ocr_frame_norm(img)
        assert fake.calls == 1, "同一帧只许 OCR 一次"
        R._obs_invalidate()
        R._ocr_frame_norm(img)
        assert fake.calls == 2, "动作后同一对象也须重 OCR"
    finally:
        R._obs_end()
    R._OBS["bgr"] = None


def test_flow_step_wraps_obs_and_actions_invalidate():
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert "_obs_begin()" in src and "_obs_end()" in src
    i = src.index("def flow_step_once(")
    j = src.index("\ndef ", i + 10)
    body = src[i:j]
    assert "_obs_begin()" in body and "_obs_end()" in body
    for prim in ("def _send_key_raw(", "def _send_click_norm(", "def _park_cursor_mid(", "def _left_click("):
        k = src.index(prim)
        seg = src[k:k + 1400]
        assert "_obs_invalidate()" in seg, f"{prim} 之后必须作废快照"
    auto = (ROOT / "src/sr_od/app/div_uni/m7a_compat/automation.py").read_text(encoding="utf-8")
    assert "_ACTION_HOOKS" in auto and "_notify_action()" in auto


def test_click_phys_invalidates_obs_snapshot(monkeypatch):
    """★ 2026-12-16「A」根因：frame_ops.click_phys 走 pyautogui、原来没通知动作钩子
    ⇒ 一步内点完卡/确认，detect_state() 读到的仍是点之前的缓存帧
    （实机 14:53/14:59/15:03 三次选择页 BLOCKED_NO_SELECTION；下一步才看到已变成选站）。
    """
    from sr_od.app.div_uni.m7a_compat import frame_ops as F

    class FakePY:
        @staticmethod
        def size():
            return (3840, 2160)

        @staticmethod
        def moveTo(*a, **k):
            pass

        @staticmethod
        def click(*a, **k):
            pass

    monkeypatch.setattr(F, "pyautogui", FakePY, raising=False)
    # ★ 2026-12-22：click_phys 的点击改成 SendInput 了（不再 pyautogui.click）——测试里必须挡掉，
    #   否则 pytest 会真的向桌面发一次鼠标点击（光标处 1920,1080 = 屏幕中央）。
    monkeypatch.setattr(F, "_sendinput_left_click", lambda *a, **k: True, raising=False)
    # ★ 2026-12-29（作者 A）：click_phys 加了前台确认 + SendInput 绝对移动 —— 测试里挡掉（不然会真发输入）
    monkeypatch.setattr(F, "_ensure_foreground", lambda: True, raising=False)
    monkeypatch.setattr(F, "_sendinput_move_abs", lambda x, y: 1, raising=False)
    monkeypatch.setattr(F, "_send_mouse_input", lambda dx, dy, flags: 1, raising=False)
    # ★ 2026-12-29（作者 B）：拟人化移动 —— 测试里挡掉（不然要走真实轨迹+真 sleep）
    monkeypatch.setattr(F, "_cursor_pos", lambda: (100, 100), raising=False)
    monkeypatch.setattr(F, "_human_move_path", lambda *a, **k: [(1920, 1080, 0.0)], raising=False)
    calls = {"n": 0}

    def fake_grab():
        calls["n"] += 1
        return "FRAME%d" % calls["n"]

    monkeypatch.setattr(R, "_frame_grab_uncached", fake_grab)
    R._obs_begin()
    try:
        assert R._frame_grab() == "FRAME1"
        F.click_phys(1920, 1080, hover=0.0, settle=0.0)
        assert R._OBS["bgr"] is None, "click_phys 之后必须作废观测快照（否则读到旧帧）"
        # ★ 2026-12-28：click_phys 的动作钩子现在还会触发「动作级持续存证」钩子（它自己抓一帧，
        #   会多消耗一次 fake_grab）⇒ 下一帧不一定是 FRAME2；只断言「不是旧帧」。
        fr = R._frame_grab()
        assert fr != "FRAME1", "click_phys 之后必须重抓（不能读到旧帧）"
    finally:
        R._obs_end()
        R._OBS["bgr"] = None
        R._OBS["rows"] = None


def test_click_phys_source_notifies_action_hook():
    src = (ROOT / "src/sr_od/app/div_uni/m7a_compat/frame_ops.py").read_text(encoding="utf-8")
    i = src.index("def click_phys(")
    seg = src[i:]   # ★ 2026-12-29：函数变长（拟人化移动），固定 2600 字窗口不够 —— 取到文件尾
    assert "_notify_action()" in seg, "click_phys 里必须通知动作钩子（P1 快照作废）"


def test_asud_io_primitives_notify_action_hook():
    """★ 2026-12-16（作者「统一」）：asud 的输入原语（SendInput / mouse_event）也要通知快照作废。"""
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/asud/_io.py").read_text(encoding="utf-8")
    assert "def _notify_action()" in src
    for fn in ("rel_move", "key_down", "key_up", "click"):
        i = src.index("def %s(" % fn)
        seg = src[i:src.index("\ndef ", i + 5)]
        assert "_notify_action()" in seg, "%s 里必须调 _notify_action()" % fn


def test_no_direct_pyautogui_actions_outside_frame_ops():
    """输入动作只准走 frame_ops.click_phys / asud._io 原语（两者都挂钩子）。

    例外：asud/utils.py 的一处 pyautogui.drag（旧移植代码，drag 后紧跟 _io._notify_action()）。
    """
    import ast as _ast

    acts = {"click", "moveTo", "moveRel", "drag", "dragTo", "press",
            "keyDown", "keyUp", "typewrite", "write", "scroll"}
    root = ROOT / "src/sr_od/app/div_uni"
    bad = []
    for p in sorted(root.rglob("*.py")):
        rel = str(p.relative_to(root)).replace("\\", "/")
        try:
            tree = _ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute):
                v = node.func.value
                if isinstance(v, _ast.Name) and v.id == "pyautogui" and node.func.attr in acts:
                    if rel == "m7a_compat/frame_ops.py":
                        continue
                    if rel == "m7a_port/asud/utils.py" and node.func.attr == "drag":
                        continue
                    bad.append("%s:%d %s" % (rel, node.lineno, node.func.attr))
    assert not bad, "直接调 pyautogui 的输入动作（必须走统一入口 + 挂钩子）：\n" + "\n".join(bad)


def test_rel_move_invalidates_obs_snapshot():
    """★ 2026-12-17（run28 2/13 商店走偏根因）：相对鼠标移动＝转视角＝输入动作，必须作废 P1 快照。

    事故：`_rotate_feature_to_center` 里 `_mouse_move_rel(counts)` → `_rel_move` 直接 SendInput、
    没调 `_obs_invalidate()` ⇒ 下一轮 `getter()`（`_frame_door_box` → `_frame_grab`）拿到**同一帧**
    ⇒ 门框/err 不变（run28 22:20:15 与 22:20:17 两轮 err=-112 框完全一致）⇒ 判「转向无效」⇒ 居中超时
    ⇒ 走重置（暂离点击又点空，左键在世界上=普攻带位移）⇒ 人飘到人行道、门被树挡。
    `_turn_camera` / `_mouse_move_rel` 都走 `_rel_move`，所以只改这一处漏斗。
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py").read_text(encoding="utf-8")
    for fn in ("_rel_move", "_rel_drag"):
        i = src.index("def %s(" % fn)
        j = src.index(chr(10) + "def ", i + 5)
        body = src[i:j]
        assert "_obs_invalidate()" in body, "%s 必须调 _obs_invalidate（P1：转视角是输入动作）" % fn
