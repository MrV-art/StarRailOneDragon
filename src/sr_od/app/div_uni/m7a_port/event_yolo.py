# -*- coding: utf-8 -*-
"""事件/门检测：接入仓库自带的 `assets/m7a/model/divergent.onnx`（YOLO26n, door+event）（作者 2026-12-02 裁定）。

为什么用它（2026-12-02 实机 + 离线 bench 结论）：
  · 实机 4K 帧 **9/9 全部检出 event**，分数 0.73~0.98，框位准确；能认出「腐败交易」这种
    **油画外观的世界物件**（带透视/远近/光照）。
  · 旧的「紫色壳模板」只认紫色面板 ⇒ 油画类事件 0 检出；
    「41 张 art 平图模板匹配」在实机上会误检到角色头发，且要 5.6 秒。
  ⇒ 模型是主检测器；紫色壳那套保留为兜底（模型没命中时仍可试一次）。

模型信息（读自 onnx metadata）：
  input  images [1,3,640,640] float
  output output0 [1,300,6] = (x1,y1,x2,y2,score,cls)（end2end，已含 NMS）
  names  {0: 'door', 1: 'event'}
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[5]
MODEL = ROOT / "assets" / "m7a" / "model" / "divergent.onnx"

NAMES = {0: "door", 1: "event"}

_SESS = None
_LOAD_FAILED = False


def _session():
    """懒加载 ONNX 会话（失败只记一次，不反复重试拖慢主循环）。"""
    global _SESS, _LOAD_FAILED
    if _SESS is not None or _LOAD_FAILED:
        return _SESS
    if not MODEL.is_file():
        print(f"  [EV-YOLO] 模型缺失：{MODEL} ⇒ 事件检测退回模板法", flush=True)
        _LOAD_FAILED = True
        return None
    try:
        import onnxruntime as ort

        _SESS = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    except Exception as exc:                                # noqa: BLE001
        print(f"  [EV-YOLO] 加载失败 {type(exc).__name__}: {exc} ⇒ 退回模板法", flush=True)
        _LOAD_FAILED = True
        return None
    return _SESS


#: 事件框「不铺满整屏」不变式（作者 2026-12-02 裁定 C）。
#:  · **不设宽度上限**：实测走近同一事件 9 帧，宽占屏 8.6%→17.7%、高 20.6%→41.9% 且仍在涨
#:    ⇒ 贴脸时会更宽，设宽度上限会误杀（作者原话："万一贴脸事件导致占比真的有这么高呢"）。
#:  · 只限高度：暂停面板被误判成事件时高占屏 **98%**（角色大图）；事件再近也不会铺满 98% 高
#:    （那时镜头已进物件里）⇒ 这一条能挡住它而不伤贴脸。
MAX_H_RATIO = 0.88
#: 宽高比（沿用旧实现既有不变式；事件画框都是竖长条）
AR_RANGE = (0.45, 1.15)


#: 2026-12-02（收敛成一套判据）：把原先散在 `runner._ev_plausible` 里的两条
#: **与外观无关**的不变式搬到这里，避免"删掉旧判据顺手丢了保护"：
#:   · 最小宽度：太小的框不可能是事件（r99 假目标 56x102 就是靠它挡的）
#:   · 中心 x 范围：贴左右边缘的框是墙/柱子/招牌，不是立在场地里的事件
MIN_W_RATIO = 0.04          # 4K: 154px（实测最远的事件 329px，留足余量）
CX_RATIO = (0.104, 0.896)   # 沿用旧实现 EV_X_RANGE（1920 空间 200~1720）


def _geom_ok(box, w: int, h: int) -> bool:
    (x1, y1), (x2, y2) = box
    bw, bh = max(1, x2 - x1), max(1, y2 - y1)
    if bw < MIN_W_RATIO * w:                       # 太小 ⇒ 不是事件
        return False
    cx = (box[0][0] + box[1][0]) / 2.0
    if not (CX_RATIO[0] * w <= cx <= CX_RATIO[1] * w):   # 贴边 ⇒ 墙/柱子/招牌
        return False
    if bh / float(h) > MAX_H_RATIO:
        return False
    ar = bw / float(bh)
    return AR_RANGE[0] <= ar <= AR_RANGE[1]


def detect(bgr, conf: float = 0.35) -> list[dict]:
    """跑模型，返回 [{'kind','score','box':((x1,y1),(x2,y2))}]（原图坐标）。"""
    sess = _session()
    if sess is None or bgr is None:
        return []
    h, w = bgr.shape[:2]
    r = min(640.0 / w, 640.0 / h)
    nw, nh = int(round(w * r)), int(round(h * r))
    img = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
    px, py = (640 - nw) // 2, (640 - nh) // 2
    canvas[py:py + nh, px:px + nw] = img
    blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    blob = blob.transpose(2, 0, 1)[None]
    try:
        out = sess.run(None, {sess.get_inputs()[0].name: blob})[0][0]
    except Exception as exc:                                # noqa: BLE001
        print(f"  [EV-YOLO] 推理失败 {type(exc).__name__}: {exc}", flush=True)
        return []
    hits: list[dict] = []
    for row in out:
        x1, y1, x2, y2, score, cls = [float(v) for v in row[:6]]
        if score < conf:
            continue
        gx1 = max(0, int((x1 - px) / r))
        gy1 = max(0, int((y1 - py) / r))
        gx2 = min(w, int((x2 - px) / r))
        gy2 = min(h, int((y2 - py) / r))
        if gx2 - gx1 < 24 or gy2 - gy1 < 24:
            continue
        hits.append({
            "kind": NAMES.get(int(cls), str(int(cls))),
            "score": round(score, 3),
            "box": ((gx1, gy1), (gx2, gy2)),
        })
    # 作者裁定 C：几何不变式兜底（高度不铺满 + 宽高比合理）。**不做宽度上限**。
    _h, _w = bgr.shape[:2]
    _kept = [d for d in hits if _geom_ok(d["box"], _w, _h)]
    if len(_kept) != len(hits):
        print("  [EV-YOLO] 几何过滤剔除 %d 个候选（MAX_H_RATIO=%.2f）"
              % (len(hits) - len(_kept), MAX_H_RATIO), flush=True)
    return _kept


def event_boxes(bgr, conf: float = 0.35) -> list[tuple]:
    """只取 event 类，按分数降序，返回 **参考空间（4K）** 的 [(x1,y1),(x2,y2)]。

    ★★ 2026-12-02 修根因（作者：「所有参考空间都改成 4K」）
    旧版本这里做了 `k = 1920/w` 的换算，返回 1920 空间；而 flow 用 REF_CX=1920（**4K 中心**）
    去比 ⇒ 实测：YOLO 框 (2850,399)-(3417,1152)（4K，屏幕右侧，真实 err=+1213）
    被换算成 raw_cx=1566 ⇒ err=-354 ⇒ **转向反了** ⇒ 事件被转出画面 ⇒ 之后每帧"无检出"。
    现在**不再缩放**：模型输出即参考空间坐标，全链路一个空间。
    """
    hits = [d for d in detect(bgr, conf) if d["kind"] == "event"]
    hits.sort(key=lambda d: -d["score"])
    # ★ 2026-12-02（作者裁定）：对外一律 **4K 参考空间**，与输入帧宽无关。
    #   模型输出是"这一帧"的像素坐标：4K 帧恰好等于参考空间，1920 帧就不是。
    #   用例实测：1920 fixture 上模板中心 382 vs 标题牌 780（差 398px）就是这么来的。
    # 参考空间常量从 runner 懒加载（runner 在模块级 import 本文件 ⇒ 必须函数内 import 避免循环）
    from sr_od.app.div_uni.m7a_port.runner import REF_W as _REF_W
    w = (bgr.shape[1] if bgr is not None else _REF_W)
    k = _REF_W / max(1, w)
    return [((int(round(d["box"][0][0] * k)), int(round(d["box"][0][1] * k))),
             (int(round(d["box"][1][0] * k)), int(round(d["box"][1][1] * k))))
            for d in hits]
