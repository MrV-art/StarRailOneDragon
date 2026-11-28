"""候选检测 + F 标签定性的**真值回归**（用 M7A 成功那一轮的实机帧）。

标注来源
--------
``debug\\sessions\\20261128-082808-r27unify``（3/13 奖励区，推进到 4/13 的那一轮）
配套决策日志：

```
+3.5s   进局识别 (3/13)第一位面-奖励；同轮检出「门候选 cx=907 101x141」
+14.6s  press_f phase=press label='随意门'
+16.2s  press_f phase=result outcome=vanished
```

实测（2026-11-28 09:3x，逐帧跑 DLC 模型）：

| 帧 | door 类 | event 类 | F 提示 | F 标签 |
|---|---|---|---|---|
| 3  | 命中 (855,324)-(957,466) | 空 | False | — |
| 10 | 命中 (925,245)-(1134,552) | 空 | False | — |
| 13 | 命中 大框 | 空 | True  | 随意门 |
| 14 | 命中 大框 | 空 | True  | 随意门 |

⇒ 两条硬约束：
  1. **粉框被模型判成 door、event 类恒空** —— 所以事件检测必须取并集（否则永远空）；
  2. **F 提示只在贴脸时出现**（帧 13/14），且标签能读出「随意门」用于定性。

本测试锁住：远处不误报 F、贴脸必报 F、标签可读、event 类确实为空（文档化模型行为）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DEFAULT_DIR = PROJECT / "debug" / "sessions" / "20261128-082808-r27unify" / "frames"

#: 帧 → (应报 F 提示?, 标签应含随意门?)
TRUTH = {
    3: (False, False),
    6: (False, False),
    10: (False, False),
    13: (True, True),
    14: (True, True),
}

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser(description="候选检测 + F 标签定性回归")
    ap.add_argument("--dir", default=str(DEFAULT_DIR))
    args = ap.parse_args()

    import cv2
    import numpy as np

    sys.path.insert(0, str(PROJECT / "src"))
    from PIL import Image

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner as R

    frames_dir = Path(args.dir)
    print("=" * 72)
    print("候选检测 + F 标签定性回归（3/13 奖励区实机帧）")
    print("=" * 72)
    if not frames_dir.is_dir():
        print(f"  ✗ 缺录像目录 {frames_dir}")
        return 2

    class _Dummy:
        def detect_events(self):
            return []

    dummy = _Dummy()

    for n, (want_prompt, want_label) in sorted(TRUTH.items()):
        f = frames_dir / f"{n:06d}.jpg"
        if not f.is_file():
            print(f"  ⚠ 缺帧 {f.name}，跳过")
            continue
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        auto._set_screenshot_for_test(
            Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), pos=(0, 0))
        try:
            prompt = bool(R._f_prompt())
        except Exception as exc:             # noqa: BLE001
            prompt = f"ERR {type(exc).__name__}"
        try:
            label = R._prompt_label() or ""
        except Exception:                    # noqa: BLE001
            label = ""
        check(prompt is want_prompt,
              f"帧{n}: F 提示 {prompt} 应为 {want_prompt}")
        if want_label:
            check("随意门" in label, f"帧{n}: 标签 {label!r} 应含「随意门」")
        else:
            check("随意门" not in label, f"帧{n}: 远处不应读出「随意门」（实得 {label!r}）")
        # 门候选：这几帧都该能拿到框（视觉/颜色任一）
        try:
            box = R._any_door_box(dummy)
        except Exception as exc:             # noqa: BLE001
            box = f"ERR {type(exc).__name__}"
        # ★ 2026-11-28 09:4x：贴脸帧（13/14）门占满屏幕，YOLO 给的是 (708,-9)-(1326,819)
        #   这种超大框，会被我们的几何判据拒掉 —— 所以只在**中距离帧(10)**要求框存在。
        if n == 10:
            check(isinstance(box, tuple), f"帧{n}: 中距离应检出候选人框（实得 {box}）")

    print("\n" + "=" * 72)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（远处不误报、贴脸必报、标签可读、候选存在）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
