# -*- coding: utf-8 -*-
"""点击前光标校验 + 一条龙截图钩子不再挪鼠标 —— 2026-12-29 作者 C（A+B）。

事故（2026-12-29 21:22 栈追踪实锤）：
    one_dragon 的 operation 轮询截图 → controller.screenshot → sr_pc_controller.before_screenshot
      → mouse_move(Point(30,1030))  ⇒ 物理 (60,2060)
    正好落在 click_phys「移到目标 → hover/settle 等 0.8~1.2s → 点」的等待窗口里 ⇒ 点击落在 (60,2060)
    ⇒ 选择页「点卡没选中 / 确认点不动」（偶发，手动点没问题）。
修（C = A+B）：
    A  click_phys 点击前再读真光标：不在目标（±1px）⇒ 立刻 SendInput 绝对补移再点（≤3 次，不睡）；
       detail 记 re_pin。
    B  sr_pc_controller.before_screenshot 不再挪鼠标（抓图本身不含光标；ZZZ 一条龙/BGI 也都不挪）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _fake_env(monkeypatch, cursor_seq, target=(1942, 839)):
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
            raise AssertionError("click_phys 不许走 pyautogui.click")

    seq = list(cursor_seq)

    def _cur():
        return seq.pop(0) if seq else target

    moved = []
    clicked = []
    monkeypatch.setattr(F, "pyautogui", FakePY, raising=False)
    monkeypatch.setattr(F, "_ensure_foreground", lambda: True, raising=False)
    monkeypatch.setattr(F, "_cursor_pos", _cur, raising=False)
    monkeypatch.setattr(F, "_human_move_path", lambda *a, **k: [(target[0], target[1], 0.0)], raising=False)
    monkeypatch.setattr(F, "_sendinput_move_abs",
                        lambda x, y: moved.append((int(x), int(y))) or 1, raising=False)
    monkeypatch.setattr(F, "_send_mouse_input", lambda *a, **k: 1, raising=False)
    monkeypatch.setattr(F, "_sendinput_left_click",
                        lambda *a, **k: clicked.append(1) or True, raising=False)
    # ★ 2026-12-29：全量套件里前面的用例会把 evidence 动作钩子挂上（_action_evidence_hook 读完
    #   _LAST_ACTION_DETAIL 会 .clear()）—— 这里把 _notify_action 挡掉，否则读不到 re_pin。
    from sr_od.app.div_uni.m7a_compat import automation as _auto

    monkeypatch.setattr(_auto, "_notify_action", lambda *a, **k: None)
    return F, moved, clicked


def test_click_phys_repins_cursor_when_moved(monkeypatch):
    """点击前发现光标被挪到 (60,2060) ⇒ 立刻补移到目标再点（re_pin=1）。"""
    F, moved, clicked = _fake_env(monkeypatch, [(100, 100), (60, 2060), (1942, 839)], target=(1942, 839))
    F.click_phys(1942, 839, hover=0.0, settle=0.0)
    assert clicked == [1], "应点击一次"
    assert (1942, 839) in moved[1:], f"应在点击前补移回目标（moved={moved}）"
    d = dict(F._LAST_ACTION_DETAIL)
    assert d.get("re_pin") == 1, f"re_pin 应记为 1（实际 {d.get('re_pin')}）"
    assert d.get("cur") == [1942, 839]


def test_click_phys_no_repin_when_cursor_at_target(monkeypatch):
    """光标本来就在目标 ⇒ 不补移（re_pin=0）。"""
    F, moved, clicked = _fake_env(monkeypatch, [(100, 100), (1942, 839)], target=(1942, 839))
    F.click_phys(1942, 839, hover=0.0, settle=0.0)
    assert clicked == [1]
    assert dict(F._LAST_ACTION_DETAIL).get("re_pin") == 0


def test_before_screenshot_does_not_move_cursor():
    """B：sr_pc_controller.before_screenshot 不得再挪鼠标（原 mouse_move(Point(30,1030))）。"""
    src = (_ROOT / "src/sr_od/context/sr_pc_controller.py").read_text(encoding="utf-8")
    i = src.index("def before_screenshot")
    j = src.index("\n    def ", i + 10)
    seg = src[i:j]
    code = "\n".join(ln for ln in seg.splitlines() if not ln.strip().startswith("#"))
    assert "mouse_move" not in code and "SetCursorPos" not in code and "moveTo" not in code, (
        "before_screenshot 不许挪鼠标（会在别人点击等待窗口里把光标抢走）"
    )


def test_click_phys_source_has_cursor_check():
    """源码守卫：click_phys 点击前要校验光标并在不对时立刻补移。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_compat/frame_ops.py").read_text(encoding="utf-8")
    i = src.index("def click_phys(")
    seg = src[i:]
    assert "_re_pin" in seg, "click_phys 要有补移计数"
    assert "abs(cur2[0] - x) > 1 or abs(cur2[1] - y) > 1" in seg, "点击前要校验光标是否在目标"
    assert '"re_pin"' in seg, "detail 要记 re_pin"
