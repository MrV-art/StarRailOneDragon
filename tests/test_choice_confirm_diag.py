# -*- coding: utf-8 -*-
r"""选择页「点确认无效」诊断（2026-12-28 作者 A：先只加诊断再跑一次）。

背景：12-24 09:14 与 12-28 12:11 两次 `BLOCKED_NO_SELECTION` —— 选择祝福页卡已白框选中、
「确认」点击坐标在按钮内（OCR 中心 (3380,1914) 落在白色胶囊按钮里，画框核对过），但 20 s 后
仍是同一页（诊断帧整屏 OCR 文本 Jaccard = 1.0）。到底「点击没被游戏接受」还是「确认生效了
但判据误判同页」，现有日志定不出。
本次（只写盘 + 日志，**不改任何判定/动作**）：
  · `ui_flow._choice_confirm_diag(stage, hit, frame, wait)`：一帧 jpg（confirm_diag/<时间>_<stage>.jpg）
    + 前台窗口（hwnd/标题/是否游戏窗口）+ 点击坐标 + 白框 OCR（white_frame_page /
    selected_card_index / selected_index）；
  · `_click_button_text` 里，只有「确认/确定」才在点击**前后**各调一次（after 等 1.0 s 再抓帧）；
  · `pick_choice` 的 confirm_point 兜底路径同样前后各一次。
实测样本目录：`D:\debug_shots\choice_samples\`（`choice.SAMPLE_DIR`），诊断子目录 `confirm_diag/`。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def test_confirm_diag_writes_frame_and_logs(tmp_path, monkeypatch, caplog):
    """诊断快照：写一帧 jpg + 日志里带上 前台窗口/坐标/白框 OCR 结果。"""
    from sr_od.app.div_uni.m7a_compat import frame_ops as DU
    from sr_od.app.div_uni.m7a_port import choice as CH
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    img = np.zeros((60, 80, 3), dtype=np.uint8)
    monkeypatch.setattr(DU, "screenshot", lambda: img)
    monkeypatch.setattr(UF, "CHOICE_CONFIRM_DIAG_DIR", str(tmp_path))
    monkeypatch.setattr(CH, "white_frame_page", lambda bgr: True)
    monkeypatch.setattr(CH, "selected_card_index", lambda bgr: 0)
    monkeypatch.setattr(CH, "selected_index", lambda bgr: 0)

    with caplog.at_level("INFO"):
        UF._choice_confirm_diag("before_click", hit=(3380, 1914), label="确认")

    files = list(tmp_path.glob("*_before_click.jpg"))
    assert len(files) == 1, f"应写一帧诊断 jpg：{list(tmp_path.iterdir())}"
    msg = "\n".join(r.message for r in caplog.records)
    assert "[确认诊断] before_click button=确认" in msg and "(3380, 1914)" in msg and "fg=" in msg
    assert "白框页=True" in msg and "白框选中=0" in msg


def test_fg_window_info_shape():
    from sr_od.app.div_uni.m7a_port import ui_flow as UF

    s = UF._fg_window_info()
    assert s.startswith("fg="), s


def test_click_button_text_calls_diag_before_and_after_only_for_confirm():
    """接线：_click_button_text 里只有 确认/确定 会前后各调一次诊断（其它按钮不抓帧）。"""
    src = (ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "ui_flow.py").read_text(encoding="utf-8")
    i_diag = src.index('_diag = name in ("确认", "确定")')
    i_before = src.index('_choice_confirm_diag("before_click"')
    i_after = src.index('_choice_confirm_diag("after_click"')
    i_click = src.index("DU.click_phys(int(hit[0]), int(hit[1]), settle=1.8)")
    assert i_diag < i_before < i_click < i_after
    # confirm_point 兜底路径也应有诊断
    assert '_choice_confirm_diag("before_confirm_point"' in src
    assert '_choice_confirm_diag("after_confirm_point"' in src
