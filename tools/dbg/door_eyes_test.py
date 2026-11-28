"""「用两只白眼找随意门」的实机真值回归（`_find_door_by_eyes`）。

由来（2026-11-28 17:4x~18:2x 两轮实机）
----------------------------------------
* 只靠「粉色矩形」找门 ⇒ 把**粉色售货机**当门（75×88，宽高比 1.17，跟真门几乎一样），
  8 个方向各走 20 秒、一次 F 提示都没出现；
* 只靠颜色框再验眼睛 ⇒ 颜色框**只圈到门的一小块**（62×132，把眼睛切掉）⇒ 验不过；
* 只用「两只白圆 + 黑瞳」⇒ 又误检 UI 图标 / 灯笼（12 帧里 2 次）。

最终定稿：**眼睛（白圆 + 黑瞳 + 圆度 + 同水平线）+ 粉色主体占比 ≥25%** 两个条件同时成立。
本测试锁住：
1. M7A 进门录像的 4 帧（门清晰可见）**必须都给出框**；
2. 同一轮"没有门"的 12 个视角**必须一个都不给**；
3. 给出的框必须门在画面中段（不贴边、不进底部 HUD）。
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

POS_DIR = PROJECT / "debug" / "m7a_ref" / "20261128-001229-m7a-run" / "frames"
POS_FRAMES = (596, 604, 608, 610)
NEG_DIR = PROJECT / "debug" / "sessions" / "20261128-174216-r33vetofix" / "frames"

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
    print("用「两只白眼 + 粉色主体」找随意门 · 实机真值回归")
    print("=" * 70)

    # ① 正样本：门清晰可见的帧必须给框
    ok = 0
    for n in POS_FRAMES:
        f = POS_DIR / f"{n:06d}.jpg"
        if not f.is_file():
            print(f"  ⚠ 缺正样本帧 {f.name}")
            continue
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        box = R._find_door_by_eyes(bgr=bgr)
        check(box is not None, f"帧{n} 门可见 ⇒ 给出框（实得 {box}）")
        if box:
            ok += 1
            h, w = bgr.shape[:2]
            check(box[1][1] <= 0.86 * h, f"帧{n} 框底不压 HUD（y2={box[1][1]}）")
            check(box[0][0] > 0.03 * w and box[1][0] < 0.97 * w, f"帧{n} 框不贴左右边缘")
    check(ok >= 3, f"正样本至少 3/4 命中（实得 {ok}/4）")

    # ② 负样本：没有门的视角一个都不许给
    if not NEG_DIR.is_dir():
        print(f"  ⚠ 缺负样本目录 {NEG_DIR.name}，跳过 ②")
    else:
        files = sorted(NEG_DIR.glob("*.jpg"))
        step = max(1, len(files) // 12)
        sample = files[::step][:12]
        bad = []
        for f in sample:
            bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            box = R._find_door_by_eyes(bgr=bgr)
            if box:
                bad.append((f.stem, box))
        check(not bad, f"负样本 {len(sample)} 帧零误检（实得 {len(bad)} 次：{bad[:2]}）")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（门可见必检出、无门零误检、框不贴边不压 HUD）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
