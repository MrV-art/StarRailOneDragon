"""`asud`（ASU 走位引擎移植包）的离线回归。

为什么这样测
------------
ASU 的 `find_portal / portal_bias / aim_portal` 活在 `DivergentUniverse` 里，实例化会
抢输入、读实时画面。这里用一个**假 self**（只提供它们真正读的属性）+ **真 OCR**，
拿历史帧跑一遍 —— 不碰游戏也能验证"移植后的判据逻辑是否还成立"。

覆盖
----
1. `find_portal` 在**没有区域标签**的帧上返回 score=0（不误报）；
2. `find_portal` 在**注入"区域"文字**的帧上能选出来，且类型/偏好打分正确；
3. `portal_bias` 的几何：`(box[0]+box[1])//2 - 950`（bias=0 表示居中）；
4. `aim_portal` 在 bias 已小于容差时**不发转向指令**（不产生输入）。

用法::

    python tools\\dbg\\asud_port_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []


def _D():
    """惰性取 ASU 的 DivergentUniverse（类方法里也能用，避免局部变量名不可见）。"""
    from sr_od.app.div_uni.m7a_port.asud import diver as _diver

    return _diver.DivergentUniverse


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


class FakeTS:
    """把我们的 OCR 伪装成 ASU 的 ``ts.find_with_box``。

    ASU 的 box 约定是 ``[x1, x2, y1, y2]``（`portal_bias` 用 box[0]+box[1] 算中心 x），
    返回项形如 ``{'raw_text': str, 'box': [x1, x2, y1, y2]}``。
    """

    def __init__(self, bgr=None, injected=None):
        self._bgr = bgr
        self._injected = injected      # [(text, [x1, x2, y1, y2])]

    def find_with_box(self, box, forward=1, mode=2, **kw):
        if self._injected is not None:
            return [{"raw_text": t, "box": list(b)} for t, b in self._injected]
        if self._bgr is None:
            return []
        import cv2

        from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

        x1, x2, y1, y2 = box
        crop = self._bgr[max(0, y1):y2, max(0, x1):x2]
        if crop.size == 0:
            return []
        eng = _OcrEngine()
        res = []
        for b, (text, _score) in (eng.recognize(crop) or []):
            xs = [p[0] + x1 for p in b]
            ys = [p[1] + y1 for p in b]
            res.append({"raw_text": text or "",
                        "box": [int(min(xs)), int(max(xs)), int(min(ys)), int(max(ys))]})
        return res


def make_fake(ts):
    """只带 find_portal/aim_portal 真正会读的属性。"""
    class _Fake:
        speed = 0
        quan = 0
        bai_e = 0
        allow_e = 1
        ocr_time_list = []
        _stop = 1
        stop_move = 1

        def __init__(self, ts):
            self.ts = ts
            self.turns: list[float] = []

        def mouse_move(self, x, fine=1):        # 记录而不是真的转视角
            self.turns.append(x)

        def press(self, c, t=0):
            self.turns.append(("press", c))

        def find_portal(self, type=None):
            return _D().find_portal(self, type)

        def get_text_type(self, text, types, prefix=1):
            return _D().get_text_type(self, text, types, prefix)

        def portal_bias(self, portal):
            return _D().portal_bias(self, portal)

    return _Fake(ts)


def main() -> int:
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port.asud import diver as ad

    AsuDiver = ad.DivergentUniverse

    print("=" * 70)
    print("asud 移植包离线回归（ASU 走位引擎）")
    print("=" * 70)

    # ① 无标签帧 ⇒ 不误报
    frame_path = PROJECT / "debug" / "sessions" / "20261128-082808-r27unify" / "frames" / "000010.jpg"
    if frame_path.is_file():
        bgr = cv2.imdecode(np.frombuffer(frame_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        fake = make_fake(FakeTS(bgr=bgr))
        portal = AsuDiver.find_portal(fake)
        check(isinstance(portal, dict), f"find_portal 返回 dict（实得 {type(portal).__name__}）")
        check(portal.get("score", -1) == 0,
              f"真实帧（无区域标签）score=0（实得 {portal.get('score')}）")
    else:
        print(f"  ⚠ 缺帧 {frame_path.name}，跳过 ①")

    # ② 注入「事件（区域）」文字 ⇒ 能选中且类型正确
    injected = [("事件（区域）", [1200, 1400, 300, 340]),
                ("战斗（区域）", [300, 500, 300, 340])]
    fake2 = make_fake(FakeTS(injected=injected))
    portal2 = AsuDiver.find_portal(fake2)
    check(portal2.get("type") == "事件",
          f"偏好表里 事件(3) > 战斗(2) ⇒ 选「事件」（实得 {portal2.get('type')}）")
    check(portal2.get("score") == 3, f"事件不加权时 score=3（实得 {portal2.get('score')}）")
    bias = AsuDiver.portal_bias(fake2, portal2)
    check(bias == (1200 + 1400) // 2 - 950,
          f"portal_bias = (x1+x2)//2-950 = {bias}")

    # ③ 指定类型时加权 10
    portal3 = AsuDiver.find_portal(fake2, "战斗")
    check(portal3.get("type") == "战斗" and portal3.get("score") == 12,
          f"desired=战斗 ⇒ 选战斗且 score=2+10=12（实得 {portal3.get('type')}/{portal3.get('score')}）")

    # ④ 已居中的 portal：aim_portal 不应转视角
    centered = {"score": 3, "nums": 2, "type": "事件",
                "box": [900, 1000, 300, 340, ], "raw_text": "事件（区域）"}
    # box=[x1,x2,y1,y2] ⇒ (900+1000)//2-950 = 0
    fake4 = make_fake(FakeTS(injected=[("事件（区域）", [900, 1000, 300, 340])]))
    before = len(fake4.turns)
    AsuDiver.aim_portal(fake4, centered)
    check(len(fake4.turns) == before,
          f"居中时 aim_portal 不发转向（新增指令 {len(fake4.turns) - before}）")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（移植后的 find_portal/portal_bias/aim_portal 逻辑成立）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
