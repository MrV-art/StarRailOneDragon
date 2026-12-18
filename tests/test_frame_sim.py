# -*- coding: utf-8 -*-
"""画面相似度统一实现 `frame_sim`（作者 2026-12-18）。

标定依据（模块 docstring 有完整实测）：
    同页静止 10 对: mean_abs 1.53~2.54 | ncc 0.98~0.99
    同页带动画 1 对（祝福）: mean_abs 6.66 | ncc 0.947
    不同页 60 对: mean_abs ≥17.69 | ncc ≤0.72
⇒ 阈值 SAME_MEAN_ABS_MAX=10 / SAME_NCC_MIN=0.90 落在中间。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FRAMES = ROOT / "debug" / "frames" / "20261218"


def _FS():
    from sr_od.app.div_uni.m7a_port import frame_sim as FS

    return FS


def _imread(p):
    import cv2

    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


# ───────────── 合成帧：阈值语义 ─────────────


def test_identical_frame_is_same():
    FS = _FS()
    a = (np.random.default_rng(0).random((120, 160, 3)) * 255).astype(np.uint8)
    assert FS.same_frame(a, a.copy()) is True


def test_small_noise_is_still_same():
    FS = _FS()
    rng = np.random.default_rng(1)
    a = (rng.random((120, 160, 3)) * 255).astype(np.uint8)
    b = np.clip(a.astype(np.int16) + rng.integers(-2, 3, size=a.shape), 0, 255).astype(np.uint8)
    d = FS.similarity(a, b)
    assert d["mean_abs"] <= FS.SAME_MEAN_ABS_MAX
    assert FS.same_frame(a, b) is True


def test_brightness_shift_is_not_same():
    FS = _FS()
    rng = np.random.default_rng(2)
    a = (rng.random((120, 160, 3)) * 120 + 40).astype(np.uint8)
    b = np.clip(a.astype(np.int16) + 60, 0, 255).astype(np.uint8)
    assert FS.same_frame(a, b) is False


def test_unrelated_frame_is_not_same():
    FS = _FS()
    rng = np.random.default_rng(3)
    a = (rng.random((120, 160, 3)) * 255).astype(np.uint8)
    b = (rng.random((120, 160, 3)) * 255).astype(np.uint8)
    assert FS.same_frame(a, b) is False


def test_roi_only_looks_at_roi():
    """传了 roi → 只比那一块（外面全改也不影响「同屏」）。"""
    FS = _FS()
    rng = np.random.default_rng(4)
    a = (rng.random((300, 400, 3)) * 255).astype(np.uint8)
    b = a.copy()
    b[:, :200] = 0            # 左半全改
    assert FS.same_frame(a, b) is False
    assert FS.same_frame(a, b, roi=(0.5, 0.0, 0.5, 1.0)) is True


def test_none_frame_is_not_same():
    FS = _FS()
    a = np.zeros((10, 10, 3), dtype=np.uint8)
    assert FS.same_frame(a, None) is False
    assert FS.same_frame(None, None) is False


# ───────────── 真机帧：标定复现（缺帧则跳过） ─────────────


def _frame(name):
    p = FRAMES / name
    if not p.is_file():
        pytest.skip("缺实机帧 %s" % name)
    img = _imread(p)
    assert img is not None
    return img


def _frame_20261217(name):
    p = ROOT / "debug" / "frames" / "20261217" / name
    if not p.is_file():
        pytest.skip("缺实机帧 %s" % name)
    img = _imread(p)
    assert img is not None
    return img


def test_real_same_page_pairs_are_same():
    """同页静止（惊世奇迹 0958~0962 五帧两两）：都必须判「同屏」。"""
    FS = _FS()
    names = ["0958_092752.jpg", "0959_093006.jpg", "0960_093117.jpg", "0961_093228.jpg",
             "0962_093340.jpg"]
    imgs = [_frame(n) for n in names]
    for i in range(len(imgs)):
        for j in range(i + 1, len(imgs)):
            d = FS.similarity(imgs[i], imgs[j])
            assert FS.same_frame(imgs[i], imgs[j]) is True, (names[i], names[j], d)
            assert d["mean_abs"] <= FS.SAME_MEAN_ABS_MAX, (names[i], names[j], d)
            assert d["ncc"] >= FS.SAME_NCC_MIN, (names[i], names[j], d)


def test_real_animated_same_page_still_same():
    """同页带动画（祝福 0010 vs 0011）：mean_abs 6.66 / ncc 0.947 ⇒ 必须仍判同屏。"""
    FS = _FS()
    a = _frame_20261217("0010_001720.jpg")
    b = _frame_20261217("0011_001852.jpg")
    d = FS.similarity(a, b)
    assert d["mean_abs"] <= FS.SAME_MEAN_ABS_MAX, d
    assert d["ncc"] >= FS.SAME_NCC_MIN, d
    assert FS.same_frame(a, b) is True, d


def test_real_different_pages_are_not_same():
    FS = _FS()
    a = _frame_20261217("0010_001720.jpg")          # 祝福页
    b = _frame_20261217("0435_195114.jpg")          # 模式选择页
    assert FS.same_frame(a, b) is False
    d = FS.similarity(a, b)
    assert d["mean_abs"] >= FS.SAME_MEAN_ABS_MAX, d
    assert d["ncc"] < FS.SAME_NCC_MIN, d


def test_real_diff_distribution_min_above_threshold():
    """已知「不同页」的几对：mean_abs 必须高于阈值（标定时 60 对 min=17.69）。

    注意：不能随机跨帧——同一天的帧里本来就有同一页的相邻帧（如 run33 循环的
    惊世奇迹 0958~0962），随机抽到它们会被误当「不同页」。
    """
    FS = _FS()
    pairs = [
        ("0010_001720.jpg", "0435_195114.jpg"),   # 祝福 vs 模式选择
        ("0407_184338.jpg", "0409_184421.jpg"),   # 首领区 vs 走门
        ("0010_001720.jpg", "0425_194543.jpg"),   # 祝福 vs 大厅
    ]
    for a, b in pairs:
        ia = _frame_20261217(a)
        ib = _frame_20261217(b)
        d = FS.similarity(ia, ib)
        assert d["mean_abs"] >= FS.SAME_MEAN_ABS_MAX, (a, b, d)
        assert d["ncc"] < FS.SAME_NCC_MIN, (a, b, d)
        assert FS.same_frame(ia, ib) is False, (a, b, d)


def test_thresholds_match_calibration_record():
    """阈值必须落在标定区间内（同页 max 6.66 < 阈值 ≤ 不同页 min 17.69）。"""
    FS = _FS()
    assert 6.66 < FS.SAME_MEAN_ABS_MAX <= 17.69
    assert 0.72 < FS.SAME_NCC_MIN <= 0.947
    assert 6 < FS.SAME_AHASH_MAX <= 10
    assert 5 < FS.SAME_DHASH_MAX <= 15
