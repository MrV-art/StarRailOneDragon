# -*- coding: utf-8 -*-
"""G5 回归：`ui_flow.detect_state()` 文字分类先行（2026-12-16）。

修前：`detect_state()` 先 `screen.is_in_run()` → 它对 choice/station/popup_close/pause
都返回 True ⇒ 永远 `in_run` ⇒
  · `_left_choice()`「离开 choice」轮询恒真（点完确认立刻报生效）；
  · runner 的 `BATTLE_VETO_UI` 永远命中不了；
  · `HANDOFF_UI_STATES`（过区判据②）也永远命中不了。
修后：用这一帧已经 OCR 出来的 rows 做 classify（不再额外 OCR），非 in_run/unknown 就返回。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _stub(monkeypatch, rows, *, in_run=True):
    from sr_od.app.div_uni.m7a_compat import screen
    from sr_od.app.div_uni.m7a_port import runner as R

    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: object(), raising=False)
    monkeypatch.setattr(R, "_ocr_frame_norm", lambda *a, **k: list(rows), raising=False)
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda *a, **k: "", raising=False)
    monkeypatch.setattr(R, "_unsupported_area_exit_needed", lambda *a, **k: False, raising=False)
    monkeypatch.setattr(screen, "is_in_run", lambda *a, **k: in_run, raising=False)


def _rows(*texts):
    return [(t, 0.3, 0.3) for t in texts]


@pytest.mark.parametrize(
    "texts, expect",
    [
        (("差分宇宙", "选择奇物", "确认"), "choice"),
        (("选择祝福",), "choice"),
        (("选择下一站", "空白"), "station"),
        (("选择站点卡",), "station"),
        (("获得物品", "点击空白处关闭"), "popup_close"),
        (("暂离", "结束并结算"), "pause"),
        (("差分宇宙", "欢愉假面", "选择一张面具"), "mask"),
    ],
)
def test_specific_state_beats_in_run(monkeypatch, texts, expect):
    """选择页/站点/弹窗/暂停/面具：本帧文字认得出来 ⇒ 不再被 is_in_run 吞掉。"""
    _stub(monkeypatch, _rows(*texts), in_run=True)
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    assert F.detect_state() == expect


def test_in_run_still_when_only_stage_line(monkeypatch):
    _stub(monkeypatch, _rows("(2/13)", "位面-战斗", "确认有敌人"), in_run=True)
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    assert F.detect_state() == "in_run"


def test_unknown_rows_falls_back_to_is_in_run(monkeypatch):
    _stub(monkeypatch, [], in_run=True)
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    assert F.detect_state() == "in_run"


def test_classify_before_is_in_run_in_source():
    """静态守卫：detect_state 里 classify(rows) 必须在 screen.is_in_run() 之前。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py").read_text(encoding="utf-8")
    i = src.index("def detect_state")
    seg = src[i:i + 4000]
    # 只看**代码行**（注释里也提到了 `screen.is_in_run()`，别被它们坑了）
    code = "\n".join(l for l in seg.split("\n") if not l.strip().startswith("#"))
    assert "classify(" in code
    assert code.index("classify(") < code.index("if screen.is_in_run():")
