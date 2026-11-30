# -*- coding: utf-8 -*-
"""**事件识别回归集**（作者 2026-11-30 硬要求）：

    「以后改事件的相关识别必须要所有正样本和负样本都测试通过」

正样本 = `assets/du/events_all/` + `events_b` + `events_c` + `events_d`（共 242 张事件立绘裁剪）
负样本 = `assets/du/negatives/crops/`（误检素材：灯泡 UI、角色名文字…）

判据 = `event_templates.verify_event_crop()`（饱和度 + 色彩丰富度）。
任何对事件识别的改动，只要跑 `pytest tests/test_event_verifier_regression.py` 就必须全绿。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

ASSETS = ROOT / "assets" / "du"
POS_DIRS = ("events_all", "events_b", "events_c", "events_d")
NEG_DIR = ASSETS / "negatives" / "crops"


def _imread(path: Path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def _pos_files():
    out = []
    for d in POS_DIRS:
        p = ASSETS / d
        if p.is_dir():
            out.extend(sorted(p.glob("*.png")))
    return out


def _neg_files():
    return sorted(NEG_DIR.glob("*.png")) if NEG_DIR.is_dir() else []


def test_positive_samples_all_verdict_pass():
    """**全部正样本必须通过**（少一张都算失败）。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    files = _pos_files()
    assert len(files) >= 100, f"正样本太少（{len(files)}），素材库是不是丢了？"
    bad = []
    for p in files:
        img = _imread(p)
        if img is None:
            continue
        ok, s_mean, cf = ET.verify_event_crop(img)
        if not ok:
            bad.append((p.name, round(s_mean, 1), round(cf, 1)))
    assert not bad, f"有 {len(bad)}/{len(files)} 张正样本被判成非事件：{bad[:6]}"


def test_negative_samples_all_verdict_reject():
    """**全部负样本必须被拒**（放过任何一个都算失败）。

    负样本会越攒越多（每次误检都存进来），所以这里不设上限。
    """
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    files = _neg_files()
    if not files:
        pytest.skip("还没有负样本素材")
    bad = []
    for p in files:
        img = _imread(p)
        if img is None:
            continue
        ok, s_mean, cf = ET.verify_event_crop(img)
        if ok:
            bad.append((p.name, round(s_mean, 1), round(cf, 1)))
    assert not bad, f"有 {len(bad)}/{len(files)} 张负样本被误判成事件：{bad}"


def test_thresholds_are_separated_by_data():
    """阈值必须真的落在一个"正/负都满足"的区间里（防止以后乱调）。"""
    from sr_od.app.div_uni.m7a_port import event_templates as ET

    pos_s = []
    for p in _pos_files():
        img = _imread(p)
        if img is not None:
            pos_s.append(ET._crop_feats(img)[0])
    neg_s = []
    for p in _neg_files():
        img = _imread(p)
        if img is not None:
            neg_s.append(ET._crop_feats(img)[0])
    assert pos_s, "没有正样本"
    lo_pos = min(pos_s)
    hi_neg = max(neg_s) if neg_s else 0.0
    assert hi_neg < ET.EV_S_MIN <= lo_pos, (
        f"EV_S_MIN={ET.EV_S_MIN} 不在 (负样本最大 {hi_neg:.1f}, 正样本最小 {lo_pos:.1f}] 区间内")
