# -*- coding: utf-8 -*-
"""「未支持区域 ⇒ 退出并结算」四层闸回归（2026-12-14 作者定案）。

判据：`runner._unsupported_area_exit_needed(rows=..., frame=...)`
  L1 阶段行存在（战斗中阶段行被隐藏 ⇒ 自然挡掉）
  L2 区域名**精确等于** `ui_flow.UNSUPPORTED_AREA_ACTIONS` 里的类型，且无冲突词
  L3 双源一致：全屏 OCR 的阶段行 + 左上角裁剪都读到同一个类型
  L4′ 与「本次选卡选中的区域名」一致（读档进入没有记录 ⇒ 放行）

★ 不做「连续 N 次」：原地重复判同一张图不增加证据（作者指出）。

防护方向：**宁可漏，不可误** —— 误判会点「结束并结算」把整局进度弄没。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _rows(area: str, n: int = 2):
    return [("差分宇宙", 0.07, 0.04), (f"({n}/13）第一位面-{area}", 0.09, 0.03)]


def _setup(monkeypatch, *, rows_area="冒险", crop_area="冒险", last_selected=""):
    R = _R()
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: f"（2/13）第一位面-{crop_area}",
                        raising=False)
    meta = {"area": last_selected, "expect_cur": "2"} if last_selected else {}
    monkeypatch.setattr(R, "_load_last_selected_meta", lambda: meta, raising=False)
    monkeypatch.setattr(R, "_frame_grab", lambda *a, **k: "frame", raising=False)
    return R, _rows(rows_area)


def test_adventure_confirmed(monkeypatch):
    R, rows = _setup(monkeypatch)
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == "冒险"


def test_station_scan_select_matches(monkeypatch):
    """选卡时读到的就是「冒险」⇒ 来源一致，通过。"""
    R, rows = _setup(monkeypatch, last_selected="冒险")
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == "冒险"


def test_selected_other_area_vetoes(monkeypatch):
    """选卡明明选的是战斗、进区却读到冒险 ⇒ 不信（宁可漏）。"""
    R, rows = _setup(monkeypatch, last_selected="战斗")
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == ""


def test_normal_areas_never_trigger(monkeypatch):
    for area in ("战斗", "事件", "财富", "商店", "首领", "休整", "奖励", "遭遇", "异常", "铸造", "空白"):
        R, rows = _setup(monkeypatch, rows_area=area, crop_area=area)
        assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == "", f"{area} 不该触发"


def test_single_source_only_vetoes(monkeypatch):
    """只有全屏读到了冒险、裁剪没读到 ⇒ 不触发。"""
    R, rows = _setup(monkeypatch, rows_area="冒险", crop_area="战斗")
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == ""


def test_empty_rows_vetoes(monkeypatch):
    R, _ = _setup(monkeypatch)
    assert R._unsupported_area_exit_needed(rows=[], frame="frame") == ""


def test_conflict_word_vetoes(monkeypatch):
    """区域名里出现别的类型词 ⇒ 不可信（如「战斗冒险」这种糊在一起的 OCR）。"""
    R = _R()
    monkeypatch.setattr(R, "_stage_text_from_frame", lambda f: "（2/13）第一位面-战斗冒险",
                        raising=False)
    monkeypatch.setattr(R, "_load_last_selected_meta", lambda: {}, raising=False)
    rows = [("(2/13）第一位面-战斗冒险", 0.09, 0.03)]
    # `_canon_station` 会取最长匹配（战斗）⇒ 不会判成冒险；这里是额外保险
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") in ("", "战斗")


def test_state_machine_has_adventure_exit_row():
    from sr_od.app.div_uni.m7a_port import ui_flow as F

    assert "adventure_exit" in [r[0] for r in F.EXIT], "状态机 EXIT 表要有 adventure_exit"
    assert "冒险" in F.UNSUPPORTED_AREA_ACTIONS, "表里要有冒险"
    assert F.UNSUPPORTED_AREA_ACTIONS["冒险"] == "settle_exit"

def test_stale_record_does_not_veto(monkeypatch):
    """旧键 `last_selected_area='战斗'`（无 meta）⇒ 忽略（读档/换局，记录过期）。"""
    R, rows = _setup(monkeypatch)
    monkeypatch.setattr(R, "_load_last_selected_meta", lambda: {}, raising=False)
    monkeypatch.setattr(R, "_load_last_selected_area", lambda: "战斗", raising=False)
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == "冒险"


def test_record_for_same_stage_vetoes(monkeypatch):
    """选卡记录说「战斗」，且阶段号对得上（expect_cur=2）⇒ 不信冒险。"""
    R, rows = _setup(monkeypatch, last_selected="战斗")
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == ""


def test_record_for_other_stage_does_not_veto(monkeypatch):
    """记录是上一局的（expect_cur=5，当前是 2）⇒ 当过期，放行。"""
    R, rows = _setup(monkeypatch)
    monkeypatch.setattr(R, "_load_last_selected_meta",
                        lambda: {"area": "战斗", "expect_cur": "5"}, raising=False)
    assert R._unsupported_area_exit_needed(rows=rows, frame="frame") == "冒险"

def test_single_step_dispatches_adventure_exit():
    """★ 2026-12-15 单步调试：`_flow_step_once_raw` 必须有 adventure_exit 分支。

    之前没有 ⇒ 单步直接回「暂不处理（只记录）」（实测 12:57:40 的输出），
    冒险区永远不会走 settle_exit。
    """
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    assert 'if kind == "adventure_exit":' in src, "单步缺 adventure_exit 分支"
    i = src.index('if kind == "adventure_exit":')
    seg = src[i:i + 700]
    assert 'settle_exit' in seg, "要调 ui_flow 的 settle_exit（唯一实现）"
    assert "_act(" in seg

def test_settle_exit_dismisses_popup_first():
    """单步实测：2/13 冒险·抓扑满挑战 浮层在时 ESC 打不开暂停面板 ⇒ settle_exit 必须先关浮层。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/ui_flow.py").read_text(encoding="utf-8")
    i = src.index('if kind == "settle_exit":')
    j = src.index("if kind == ", i + 10)
    body = src[i:j]
    assert "_panel_prompt_present()" in body, "要先看有没有「点击空白处关闭」浮层"
    assert "_dismiss_panels_fast(" in body, "要用已有关浮层的唯一实现"
    assert body.index("_panel_prompt_present") < body.index('auto.press_key("esc")'), "先关浮层再 ESC"
    assert "min_y_ratio=0.60" in body, "确认框按钮在 y≈0.72，门槛 0.75 会把它过滤掉"


def test_dismiss_panels_fast_no_double_scale():
    """4K 帧已经按原生像素；再乘 _native_scale() 会点到屏幕外（实测 py=4017 > 2160）。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent
           / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _dismiss_panels_fast")
    j = src.index("def _panel_prompt_present")
    body = src[i:j]
    assert "PANEL_SAFE_POINT[0] * k" not in body and "PANEL_SAFE_POINT[1] * k" not in body
    assert "PANEL_SAFE_POINT[0])" in body and "PANEL_SAFE_POINT[1])" in body
