# -*- coding: utf-8 -*-
"""画面相似度（统一实现）—— 「两张帧像不像 / 画面变没变」的唯一入口。

作者 2026-12-18：
    「能否通过算法判断 2 张 4k 图片相似度，这样也方便我们判断卡点而不是硬等」
    「我们这个肯定是要工程全局生效的，这样方便我们监控而不会漏掉」

做法（都在 64×36 灰度缩略图上算；4K→1920→64×36，一次 ~5ms）：
    · mean_abs  平均绝对灰度差（0~255）；与 runner 里旧的 `_sig_diff` 同义，统一口径
    · ncc       归一化相关系数（-1~1）
    · ahash     均值哈希（8×8 → 64 位；比的是平均亮度）
    · dhash     差值哈希（8×8 → 64 位；比的是相邻像素梯度）
    · phash     DCT 感知哈希（8×8 → 64 位）—— **本工程 UI 上不稳**（同页带动画时
                汉明 13，已超过「不同页」最小值 10），只作参考、**不参与判定**

公开资料（汉明距离 0~64，越小越像；64 位常取 <5 视为同图）：
    * aHash=亮度均值、dHash=梯度、pHash=DCT 频域 —— 见阿里云《图片相似度计算及检索调研》
    * imagehash 官方用法就是 hamming —— https://github.com/johannesbuchner/imagehash
    * ⚠ 默认阈值的感知哈希误报率高，阈值须在本机画面上标定（WACV 2026 那篇 visually identical 检测）

本机实测（2026-12-18，`debug/frames/`，1920 后再 64×36 灰度）：
    同页静止 10 对（惊世奇迹 0958~0962）: mean_abs 1.53~2.54 | ncc 0.98~0.99 | aHash 0~2 | dHash 0~4 | pHash 2~4
    同页带动画 1 对（祝福 0010 / 0011）:   mean_abs 6.66      | ncc 0.947     | aHash 6   | dHash 5   | pHash 13
    不同页 60 对（随机跨帧）:              mean_abs ≥17.69（中位 46.7）| ncc ≤0.72 | aHash ≥10 | dHash ≥15 | pHash ≥10

⇒ 判定阈值（下面 `SAME_*`）：**mean_abs ≤ 10 且 ncc ≥ 0.90 才算同屏**。
   aHash/dHash 可当二票（≤8）；pHash 不可用（同页 13 vs 不同页 10 重叠）。
   全屏 vs ROI：全屏会被待机呼吸/镜头/光效抬 diff（旧 `_screen_sig` 踩过），
   要判「这一块变没变」就传 `roi=(x,y,w,h)`（0~1 归一化，同 `_panel_sig` 的 crop）。

注意：本模块只算「像不像」，**不做 OCR**、不发任何输入。调用方拿帧进来（`_frame_grab()`）。
"""
from __future__ import annotations

THUMB_W, THUMB_H = 64, 36

#: 同屏阈值（本机标定，见模块 docstring；改之前先跑 tests/test_frame_sim.py 的标定用例）
SAME_MEAN_ABS_MAX = 10.0
SAME_NCC_MIN = 0.90
SAME_AHASH_MAX = 8
SAME_DHASH_MAX = 8


def _gray_thumb(img, roi=None):
    """BGR 帧（任意尺寸）→ 64×36 float32 灰度缩略图；roi=(x,y,w,h) 为 0~1 归一化裁剪。"""
    import cv2
    import numpy as np

    if img is None:
        return None
    a = np.asarray(img)
    if a.ndim == 3 and a.shape[2] >= 3:
        a = a[:, :, :3]
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    h, w = a.shape[:2]
    if roi is not None:
        x, y, rw, rh = roi
        a = a[int(y * h):int((y + rh) * h), int(x * w):int((x + rw) * w)]
        if a.size == 0:
            return None
    if w > 1920:
        a = cv2.resize(a, (1920, 1080), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY) if a.ndim == 3 else a
    return cv2.resize(g, (THUMB_W, THUMB_H), interpolation=cv2.INTER_AREA).astype(np.float32)


def _bits8(arr):
    import numpy as np

    return int(sum(int(v) << i for i, v in enumerate(arr.ravel().astype(bool))))


def signature(img, roi=None):
    """算一张帧的指纹：{thumb, ahash, dhash, phash}（None 表示帧不可用）。"""
    import cv2
    import numpy as np

    g = _gray_thumb(img, roi)
    if g is None:
        return None
    a = cv2.resize(g, (8, 8), interpolation=cv2.INTER_AREA)
    ah = _bits8(a >= a.mean())
    d = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA)
    dh = _bits8(d[:, 1:] > d[:, :-1])
    s = cv2.resize(g, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(s)[:8, :8].copy()
    ph = _bits8(dct > np.median(dct[1:]))
    return {"thumb": g, "ahash": ah, "dhash": dh, "phash": ph}


def _hamming(a: int, b: int) -> int:
    return bin(int(a) ^ int(b)).count("1")


def compare(sig_a, sig_b) -> dict:
    """两个 fingerprint 的相似度（越大越不同：mean_abs/汉明；ncc 越小越不同）。"""
    import numpy as np

    if sig_a is None or sig_b is None:
        return {"mean_abs": 999.0, "ncc": -1.0, "ahash": 64, "dhash": 64, "phash": 64}
    a = sig_a["thumb"]
    b = sig_b["thumb"]
    if a.shape != b.shape:
        return {"mean_abs": 999.0, "ncc": -1.0, "ahash": 64, "dhash": 64, "phash": 64}
    ma = float(np.mean(np.abs(a.astype(np.float32) - b.astype(np.float32))))
    af = a.ravel().astype(np.float32)
    bf = b.ravel().astype(np.float32)
    if float(af.std()) == 0.0 or float(bf.std()) == 0.0:
        ncc = 1.0 if ma == 0.0 else 0.0
    else:
        ncc = float(np.corrcoef(af, bf)[0, 1])
        if np.isnan(ncc):
            ncc = 0.0
    return {
        "mean_abs": round(ma, 2),
        "ncc": round(ncc, 3),
        "ahash": _hamming(sig_a["ahash"], sig_b["ahash"]),
        "dhash": _hamming(sig_a["dhash"], sig_b["dhash"]),
        "phash": _hamming(sig_a["phash"], sig_b["phash"]),
    }


def similarity(img_a, img_b, roi=None) -> dict:
    """两张帧的相似度字典（见 `compare`）。"""
    return compare(signature(img_a, roi), signature(img_b, roi))


def same_frame(img_a, img_b, roi=None) -> bool:
    """两张帧是否同一画面（mean_abs ≤ 10 且 ncc ≥ 0.90；阈值见模块 docstring 标定）。

    `roi`（0~1 归一化）传了 → 只看那一块（推荐：整屏会被待机/镜头/光效抬 diff）。
    """
    d = similarity(img_a, img_b, roi)
    return bool(d["mean_abs"] <= SAME_MEAN_ABS_MAX and d["ncc"] >= SAME_NCC_MIN)
