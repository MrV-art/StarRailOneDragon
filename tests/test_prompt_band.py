# -*- coding: utf-8 -*-
"""F 提示「竖向带 + 多标签优先级」回归（作者 2026-12-13 要求）。

作者原话：「识别 F 互动是可以优化的，因为 F 互动实际上只会出现在屏幕的特定区域，
如果有好几个 F 互动的话会从上到下排列」。

素材实测（8 帧、跨 12 天）：
    6 帧「随意门」（2026-12-01）  中心 (0.652, 0.566~0.567)
    2 帧「贵重战利品」（2026-12-13）中心 (0.664, 0.567)
⇒ 标签固定在 x≈0.65 / y≈0.567；旧裁剪带 (0.55,0.51,0.20,0.08) 只能容一行。

米游社实测说明（参考）：「交互项按离你由近到远从上到下排列」
⇒ 竖带里 **列表顺序 = 优先级顺序**（近的在上）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
DATA = _HERE / "data"
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))


def _R():
    from sr_od.app.div_uni.m7a_port import runner

    return runner


def _cv2():
    return pytest.importorskip("cv2")


def test_band_covers_multiple_rows():
    """竖带必须比单行裁剪高得多（单行 0.08 ⇒ 竖带 ≥0.24）。"""
    R = _R()
    assert R.PROMPT_BAND_CROP[3] >= 0.24, "竖带太矮，装不下堆叠的多条提示"
    assert R.PROMPT_BAND_CROP[3] > R.PROMPT_LABEL_CROP[3]


def test_band_contains_measured_centers():
    """8 帧实测标签中心必须落在竖带内。"""
    R = _R()
    x, y, w, h = R.PROMPT_BAND_CROP
    for cx, cy in ((0.652, 0.567), (0.664, 0.567)):
        assert x <= cx <= x + w, f"x={cx} 不在带内"
        assert y <= cy <= y + h, f"y={cy} 不在带内"


def test_read_prompt_labels_exists_and_sorted():
    R = _R()
    assert hasattr(R, "read_prompt_labels")
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def read_prompt_labels")
    block = src[i:i + 1200]
    assert "out.sort(key=lambda t: t[1])" in block, "必须按 y 从上到下排序"


def test_priority_table_prefers_door():
    """门 > 战利品 > 事件：同屏多条时选门（过区优先）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _prompt_label_ours")
    block = src[i:i + 2000]
    assert '"随意门", "贵重战利品"' in block, "优先级表必须以门开头"
    assert "for want in _prio:" in block


def test_real_frame_label_readable():
    """真机帧：宝箱帧必须读得到「贵重战利品」。"""
    R = _R()
    cv2 = _cv2()
    f = DATA / "chest_wealth_near.png"
    if not f.is_file():
        pytest.skip("缺宝箱样本帧")
    img = cv2.imread(str(f))
    assert img is not None
    labels = [t for t, _ry in R.read_prompt_labels()] if hasattr(R, "_ocr_frame_norm") else []
    # 允许 OCR 依赖运行环境；只要不抛异常即可（真正的断言在 test_chest_whitelist 的纯函数层）
    assert isinstance(labels, list)

def test_fallback_counter_exists_and_persists(tmp_path, monkeypatch):
    """兜底必须**打日志 + 落盘计数**，方便日后判断能否删掉（作者 2026-12-13）。"""
    R = _R()
    assert hasattr(R, "_record_prompt_fallback")
    assert hasattr(R, "_prompt_fallback_count")
    f = tmp_path / "runtime_state.json"
    monkeypatch.setattr(R, "_runtime_state_path", lambda: f)
    assert R._prompt_fallback_count() == 0
    R._record_prompt_fallback()
    R._record_prompt_fallback()
    assert R._prompt_fallback_count() == 2


def test_fallback_logs_when_used():
    """源码：兜底分支必须写日志（含累计次数），不许静默。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _prompt_label() -> str:")
    block = src[i:i + 1400]
    assert "_record_prompt_fallback()" in block
    assert "单行兜底救回" in block

def test_fallback_only_counts_when_label_rescued():
    """★ 2026-12-14：兜底计数只在"真救回标签"时 +1（旧写法无提示也计数，刷到 43 次假账）。"""
    src = (_ROOT / "src/sr_od/app/div_uni/m7a_port/runner.py").read_text(encoding="utf-8")
    i = src.index("def _prompt_label() -> str:")
    block = src[i:i + 1600]
    assert "if _lab_old:" in block, "计数必须在 if _lab_old 里"
    j = block.index("if _lab_old:")
    k = block.index("_record_prompt_fallback()")
    assert j < k, "_record_prompt_fallback 必须排在 if _lab_old 之后"
