"""M7A「世界文字块」检测（`get_text_position`）的忠实度回归。

为什么这样测
------------
这个函数**不是 OCR**，是像素启发式；而且它有一条容易被忽略的语义：

```python
xx, yy, ww, hh = cv2.boundingRect(mx_cnt)      # 最大块
for cnt in contours:
    if w*h >= 4 and abs(y - yy) < 20:          # ★ 只要**同一行**的块
        res.append(...)
```

我第一次标定时漏了这条 y 过滤，把"所有轮廓"都算成文字块，得出 5 块；
加上过滤后帧 793 只有 1 块 —— 这说明**实现是对的，标定是错的**。
本测试就锁住这条语义，避免以后又被人"优化"成返回全部轮廓。

同时锁住阈值：M7A 原值 (diff<3, >247) 是按无损截图定的，我们的帧要放宽到 (12, 235)。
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

FRAMES = PROJECT / "debug" / "m7a_ref" / "20261128-001229-m7a-run" / "frames"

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
    print("世界文字块检测（M7A get_text_position 移植）忠实度回归")
    print("=" * 70)

    # ① 阈值常量：必须是放宽后的值（原值在我们的帧上检不出）
    check(R.TEXT_WHITE_DIFF == 12, f"白像素通道差阈值 = 12（实得 {R.TEXT_WHITE_DIFF}）")
    check(R.TEXT_WHITE_MIN == 235, f"白像素亮度阈值 = 235（实得 {R.TEXT_WHITE_MIN}）")
    check(R.TEXT_BLOCK_ROWS == 497, f"只处理顶部 497 行（实得 {R.TEXT_BLOCK_ROWS}）")

    # ② 「同一行」语义：返回块的 y 必须彼此接近（|Δy| < 20）
    f = FRAMES / "000793.jpg"
    if not f.is_file():
        print(f"  ⚠ 缺帧 {f.name}，跳过 ②")
    else:
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        blocks = R._world_text_blocks(clean=True, bgr=bgr)
        check(len(blocks) >= 1, f"帧793 至少 1 块（实得 {len(blocks)}）")
        if blocks:
            ys = [p[1] for p in blocks]
            check(max(ys) - min(ys) < 20,
                  f"返回块同属一行（Δy={max(ys) - min(ys)} < 20）")
            check(all(0 <= p[0] < 1920 for p in blocks), "块横坐标在画面内")

    # ③ 空白帧不误报：全黑图应返回空
    black = np.zeros((1080, 1920, 3), dtype=np.uint8)
    check(R._world_text_blocks(clean=True, bgr=black) == [], "全黑帧返回空列表")

    # ④ 纯白整块也不应被当成文字（没有"黑底包围"）
    white = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    check(R._world_text_blocks(clean=True, bgr=white) == [], "纯白整帧返回空列表")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（阈值已标定、同一行语义正确、空帧不误报）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
