# -*- coding: utf-8 -*-
"""鼠标点击通道：**必须 SendInput**（星铁吞 mouse_event）—— 作者 2026-12-22 实机观察。

由来（run56，作者盯着看：选祝福界面鼠标在「确认」上连点多次没反应）：
    run56 到 21:05 已有 **4 次 BLOCKED_NO_SELECTION、9 次「确认后仍在 choice」**；
    查下去发现三条点击通道走的还是 ``mouse_event``（本仓库 2026-11-15 早就写过的结论：
    星铁会吞 mouse_event 合成的点击；automation.py 头注释和 workbench 笔记都记着）：
      · ``frame_ops.click_phys`` → ``pyautogui.click()``（Windows 上就是 mouse_event，down/up 无间隔）
        —— ui_flow 的**所有**点击（点卡/确认/按钮/站点）都走这里；
      · ``asud._io.click`` → ``user32.mouse_event``（0.02s 按住）—— 平A（``_left_click``）走这里；
      · ``runner._sendinput_click`` → 名字叫 SendInput，实际 down/up 调的也是 ``mouse_event``。
    现在三处统一改 **SendInput 按下 → 0.05~0.06s → 抬起**（与已验证的 ``runner._send_click_norm`` 同通道）。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

FRAME_OPS = _ROOT / "src/sr_od/app/div_uni/m7a_compat/frame_ops.py"
ASUD_IO = _ROOT / "src/sr_od/app/div_uni/m7a_port/asud/_io.py"
RUNNER = _ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py"


def _func_node(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{path.name} 里找不到函数 {name}")


def _calls(node: ast.AST) -> set[str]:
    """函数体里的调用名集合（`pyautogui.click` / `time.sleep` / `u.SendInput` / `_send` …）。"""
    out: set[str] = set()
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        f = sub.func
        if isinstance(f, ast.Name):
            out.add(f.id)
        elif isinstance(f, ast.Attribute):
            parts = []
            cur = f
            while isinstance(cur, ast.Attribute):
                parts.append(cur.attr)
                cur = cur.value
            if isinstance(cur, ast.Name):
                parts.append(cur.id)
            out.add(".".join(reversed(parts)))
    return out


# ────────────────────────── 1) frame_ops.click_phys（ui_flow 全部点击） ──────────────────────────


def test_click_phys_uses_sendinput_sender_not_pyautogui_click():
    """click_phys 的点击必须走 `_sendinput_left_click`，不许再 pyautogui.click（mouse_event）。"""
    calls = _calls(_func_node(FRAME_OPS, "click_phys"))
    assert "pyautogui.click" not in calls, "click_phys 不许再走 pyautogui.click（mouse_event）"
    assert any(c.endswith("_sendinput_left_click") for c in calls), "click_phys 必须用 SendInput 点击"
    send_calls = _calls(_func_node(FRAME_OPS, "_sendinput_left_click"))
    assert any(c.endswith("SendInput") for c in send_calls), "辅助函数必须调用 SendInput"
    assert "time.sleep" in send_calls, "按下→抬起之间要有按住时长（瞬时点击会被吞）"
    assert "mouse_event" not in send_calls and "mouse_event" not in calls


def test_click_phys_calls_sendinput_sender(monkeypatch):
    """行为：click_phys 调用 `_sendinput_left_click`（而不是 pyautogui.click），且仍通知动作钩子。"""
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
            raise AssertionError("click_phys 不许再走 pyautogui.click（mouse_event）")

    sent = []
    monkeypatch.setattr(F, "pyautogui", FakePY, raising=False)
    monkeypatch.setattr(F, "_sendinput_left_click", lambda *a, **k: sent.append(1) or True)
    # ★ 2026-12-29（作者 A）：click_phys 加了前台确认 + SendInput 绝对移动 —— 测试里挡掉（不然会真发输入）
    monkeypatch.setattr(F, "_ensure_foreground", lambda: True)
    monkeypatch.setattr(F, "_sendinput_move_abs", lambda x, y: 1)
    monkeypatch.setattr(F, "_send_mouse_input", lambda dx, dy, flags: 1)
    # ★ 2026-12-29（作者 B）：拟人化移动（读光标位 → WindMouse 轨迹）—— 测试里挡掉
    monkeypatch.setattr(F, "_cursor_pos", lambda: (100, 100))
    monkeypatch.setattr(F, "_human_move_path", lambda *a, **k: [(1920, 1080, 0.0)])
    F.click_phys(1920, 1080, hover=0.0, settle=0.0)
    assert sent == [1], "click_phys 必须调用 SendInput 点击一次"


def test_click_phys_raw_input_channel_source():
    """★ 2026-12-29（作者 A）：click_phys 必须按顺序：确认前台 → SendInput 绝对移动 → 零位移相对移动 → SendInput 点击。

    （16:xx 联网结论：Unity 用 Raw Input 追踪指针，SetCursorPos 不算"光标动过" ——
      只 SetCursorPos + SendInput 点，游戏可能以为指针还在旧位置 ⇒ 点击无声无息。）
    """
    src = FRAME_OPS.read_text(encoding="utf-8")
    i = src.index("def click_phys(")
    seg = src[i:]   # ★ 2026-12-29：函数变长（拟人/校验/后置 settle），固定 4000 字窗口不够
    tokens = ("_ensure_foreground()", "_human_move_path(",
              "_sendinput_move_abs(", "_send_mouse_input(0, 0, _MOUSEEVENTF_MOVE)",
              "_sendinput_left_click(")
    for tok in tokens:
        assert tok in seg, tok
    order = [seg.index(t) for t in tokens]
    assert order == sorted(order), order
    assert "rng.uniform(0.75, 1.25)" in seg, "hover 等待要随机抖动"
    assert "rng.uniform(0.8, 1.2)" in seg, "settle 等待要随机抖动"
    assert "rng.uniform(0.04, 0.09)" in seg, "按住时长要随机"
    # _send_mouse_input 的绝对移动旗标（MOVE|ABSOLUTE|VIRTUALDESK）在 _sendinput_move_abs 里
    assert "_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK" in src


def test_click_phys_norm_abs_math():
    """_norm_abs：屏幕坐标 → SendInput 绝对坐标（虚拟桌面归一化 0..65535）。"""
    from sr_od.app.div_uni.m7a_compat import frame_ops as F

    assert F._norm_abs(0, 0, 0, 0, 3840, 2160) == (0, 0)
    assert F._norm_abs(3839, 2159, 0, 0, 3840, 2160) == (65535, 65535)
    nx, ny = F._norm_abs(1920, 1080, 0, 0, 3840, 2160)
    assert abs(nx - 32767) <= 100 and abs(ny - 32767) <= 100
    assert F._norm_abs(1920, 0, 1920, 0, 1920, 1080) == (0, 0)   # 虚拟桌面原点偏移（多屏）


# ────────────────────────── 2) asud._io.click（平A） ──────────────────────────


def test_asud_io_click_uses_sendinput():
    """_io.click（平A 点击）必须改 SendInput，不许再 mouse_event。"""
    calls = _calls(_func_node(ASUD_IO, "click"))
    assert "mouse_event" not in calls, "_io.click 还在调 mouse_event"
    assert "_send" in calls, "必须走本模块的 SendInput 封装 _send"
    assert "time.sleep" in calls, "按下→抬起要有按住时长"
    src = ASUD_IO.read_text(encoding="utf-8")
    assert "MOUSEEVENTF_LEFTDOWN" in src and "MOUSEEVENTF_LEFTUP" in src


# ────────────────────────── 3) runner._sendinput_click ──────────────────────────


def test_runner_sendinput_click_is_really_sendinput():
    """名字叫 SendInput 就必须真的走 SendInput：委托 `_send_click_norm` + 保留前台确认。"""
    calls = _calls(_func_node(RUNNER, "_sendinput_click"))
    assert "mouse_event" not in calls, "_sendinput_click 还在调 mouse_event"
    assert "_send_click_norm" in calls, "必须委托已验证的 SendInput 通道 _send_click_norm"
    assert "_ensure_foreground" in calls, "L9：发输入前必须确认前台"


def test_runner_sendinput_click_delegates_with_frame_ratio(monkeypatch):
    """行为：物理坐标按当前帧分辨率折算成比例交给 `_send_click_norm`。"""
    from sr_od.app.div_uni.m7a_port import runner as R

    class FakeFrame:
        shape = (2160, 3840, 3)

    got = []
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: FakeFrame(), raising=False)
    monkeypatch.setattr(R, "_ensure_foreground", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(R, "_send_click_norm", lambda rx, ry: got.append((round(rx, 4), round(ry, 4))) or True,
                        raising=False)
    assert R._sendinput_click(960, 540) is True
    assert got == [(0.25, 0.25)], got


def test_click_phys_callers_unchanged():
    """回归守卫：ui_flow 仍只走 frame_ops.click_phys（唯一实现）；别在 ui_flow 里另写点击。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    assert "click_phys(" in src
    assert "pyautogui.click(" not in src and "mouse_event" not in src
