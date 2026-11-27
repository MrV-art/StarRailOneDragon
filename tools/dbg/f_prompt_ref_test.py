"""F 提示判据的**真值回归**：用 M7A 成功进门那 264 秒的实机录像当标注集。

标注来源（可复查）
------------------
``debug\\m7a_ref\\20261128-001229-m7a-run``（4fps，1049 帧）配套日志：

```
00:14:53  选择祝福（最后一个）
00:15:06  成功进入随意门        ← 这一秒对应帧 ≈ 604~616
```

实测（2026-11-28 04:1x）：
  * 帧 588 / 596 / 604 / 608 ⇒ 门前 3~10 m，**没有** F 提示、没有「随意门」文字；
  * 帧 **610 / 612** ⇒ 门贴脸，``_f_prompt()`` True、``_door_icon()`` True、标签 = 「随意门」；
  * 帧 614 / 616 ⇒ 已进门（画面变成面具/加载），提示消失。

所以本测试锁住三件事：
  1. 远处**不能**误报 F 提示（否则会乱按 F）；
  2. 贴脸时**必须**报 F 提示（否则永远进不了门）；
  3. 标签能读出「随意门」（用于区分台座）。

用法::

    python tools\\dbg\\f_prompt_ref_test.py            # 用默认录像
    python tools\\dbg\\f_prompt_ref_test.py --dir <录像目录>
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
DEFAULT_DIR = PROJECT / "debug" / "m7a_ref" / "20261128-001229-m7a-run" / "frames"

#: 标注：帧号 → (应报 F 提示?, 应能读出「随意门」?)
TRUTH = {
    588: (False, False),
    596: (False, False),
    604: (False, False),
    608: (False, False),
    610: (True, True),
    612: (True, True),
}

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser(description="F 提示判据真值回归")
    ap.add_argument("--dir", default=str(DEFAULT_DIR))
    args = ap.parse_args()

    import cv2
    import numpy as np

    sys.path.insert(0, str(PROJECT / "src"))
    from PIL import Image

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner as R

    frames_dir = Path(args.dir)
    print("=" * 70)
    print("F 提示判据真值回归（M7A 成功进门录像）")
    print("=" * 70)
    print(f"  录像：{frames_dir}")

    for n, (want_prompt, want_label) in sorted(TRUTH.items()):
        f = frames_dir / f"{n:06d}.jpg"
        if not f.is_file():
            print(f"  ⚠ 缺帧 {f.name}，跳过")
            continue
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            print(f"  ⚠ 读不了 {f.name}，跳过")
            continue
        auto._set_screenshot_for_test(
            Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), pos=(0, 0))
        try:
            got_prompt = bool(R._f_prompt())
        except Exception as exc:             # noqa: BLE001
            got_prompt = f"ERR {type(exc).__name__}"
        try:
            label = R._prompt_label() or ""
        except Exception:                    # noqa: BLE001
            label = ""
        check(got_prompt is want_prompt,
              f"帧{n}: F 提示 {got_prompt} 应为 {want_prompt}")
        if want_label:
            check("随意门" in label, f"帧{n}: 标签 {label!r} 应含「随意门」")
        else:
            check("随意门" not in label, f"帧{n}: 远处不应读出「随意门」（实得 {label!r}）")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（远处不误报、贴脸必报、标签可读）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
