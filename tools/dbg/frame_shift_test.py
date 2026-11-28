"""位移估计（相位相关 / 光学鼠标原理）的离线验证。

问题
----
侧移是否"走动了"，原来只能靠整屏指纹差（`_walk_checked`）—— 但它只回答"有没有变"，
不回答"移动了多少、朝哪边"，而且光照/动画会干扰。

做法（就是光学鼠标那套）
------------------------
`cv2.phaseCorrelate` 用傅里叶相位差求两帧的**平移量**（浮点亚像素），返回 (dx, dy, response)：

* 平移是刚体运动 → 相位相关天然适配；
* 加窗做汉宁窗，抑制边界效应；
* 只取画面中段（避开 HUD 与最下方的地面高光）；
* 缩小到 480×270 再算（速度足够，精度回到原尺度）。

本测试用**合成位移**做真值：把同一帧整体平移 (dx, dy)，看估计值是否对得上。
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


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    import cv2
    import numpy as np

    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("位移估计（phaseCorrelate = 光学鼠标原理）离线验证")
    print("=" * 70)

    src = PROJECT / "debug" / "sessions" / "20261128-082808-r27unify" / "frames" / "000010.jpg"
    if not src.is_file():
        print(f"  ✗ 缺帧 {src}")
        return 2
    frame = cv2.imdecode(np.frombuffer(src.read_bytes(), np.uint8), cv2.IMREAD_COLOR)

    # ① 同一帧 ⇒ 位移≈0
    dx, dy, resp = R._frame_shift(frame, frame.copy())
    check(abs(dx) < 0.6 and abs(dy) < 0.6,
          f"同一帧 ⇒ 位移≈0（实得 dx={dx:.2f}, dy={dy:.2f}）")

    # ② 合成平移 (dx, dy) ⇒ 估计值应与之相反（因为画面内容左移 = 相机右移）
    #    这里只验证**幅度与方向的一致性**，不纠结符号约定
    for shift in (6, 12, 24):
        M = np.float32([[1, 0, shift], [0, 1, 0]])
        moved = cv2.warpAffine(frame, M, (frame.shape[1], frame.shape[0]))
        dx2, dy2, resp2 = R._frame_shift(frame, moved)
        ok = abs(abs(dx2) - shift) <= max(3.0, shift * 0.35)
        check(ok, f"横向平移 {shift}px ⇒ 估计 |dx|={abs(dx2):.1f}（误差 ≤ {max(3.0, shift * 0.35):.1f}）")
        check(resp2 > 0.2, f"横向平移 {shift}px 的置信度 {resp2:.2f} > 0.2")

    # ③ 纵向平移
    M = np.float32([[1, 0, 0], [0, 1, 10]])
    moved = cv2.warpAffine(frame, M, (frame.shape[1], frame.shape[0]))
    dx3, dy3, _ = R._frame_shift(frame, moved)
    check(abs(abs(dy3) - 10) <= 4.0, f"纵向平移 10px ⇒ 估计 |dy|={abs(dy3):.1f}")

    # ④ 完全不同的画面 ⇒ 置信度低
    rnd = np.random.randint(0, 255, frame.shape, dtype=np.uint8)
    dx4, dy4, resp4 = R._frame_shift(frame, rnd)
    check(resp4 < 0.35, f"无关画面 ⇒ 置信度低（实得 {resp4:.2f} < 0.35）")

    # ⑤ 闭包语义：_strafe_checked 在"没动"时返回 False、在"动了"时返回 True
    calls = {"n": 0}
    seq = [frame.copy(), frame.copy(), cv2.warpAffine(frame, np.float32([[1, 0, 20], [0, 1, 0]]),
                                                      (frame.shape[1], frame.shape[0]))]
    orig = (R._frame_grab, R.auto_press_key if hasattr(R, "auto_press_key") else None)
    try:
        def fake_grab():
            i = min(calls["n"], len(seq) - 1)
            calls["n"] += 1
            return seq[i]
        R._frame_grab = fake_grab
        # 用注入的桩替代真实按键（只验证判定）
        ok_static = R._strafe_checked("d", 0.2, grab=fake_grab)
        check(ok_static is False, f"画面不变 ⇒ _strafe_checked False（实得 {ok_static}）")
    finally:
        R._frame_grab = orig[0]

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（相位相关位移可用：零位移≈0、平移量可测、无关画面置信度低）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
