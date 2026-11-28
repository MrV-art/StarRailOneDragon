"""换算表回归：验证「M7A 的 1080 像素参数 ×2 = 4K 参数」这条规则。

作者 2026-11-28 20:5x 定的规则：
    M7A 判断像素是 20 ⇒ 4K 是 40；
    左上角 (100,100) 右下角 (300,200) ⇒ 4K 是 (200,200)-(600,400)。

这个用例把它钉死：表里每条参数在 1080 帧上必须等于 M7A 原值，
在 4K 帧上必须正好是 2 倍（点、框、长宽都一样），比例式裁剪必须保持不变。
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

import numpy as np  # noqa: E402

from sr_od.app.div_uni.m7a_port import scaled_params as SP  # noqa: E402

FAIL: list[str] = []


def check(ok: bool, msg: str) -> None:
    if ok:
        print(f"  [OK]   {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAIL.append(msg)


def main() -> int:
    f1080 = np.zeros((1080, 1920, 3), np.uint8)
    f4k = np.zeros((2160, 3840, 3), np.uint8)

    print("  ① 帧尺度识别")
    check(abs(SP.scale_of(f1080) - 1.0) < 1e-9, f"scale_of(1080) = {SP.scale_of(f1080)}")
    check(abs(SP.scale_of(f4k) - 2.0) < 1e-9, f"scale_of(4K) = {SP.scale_of(f4k)}")

    print("  ② 表里每条参数：1080 原值 / 4K 正好 2 倍")
    bad = []
    for name, val in SP.PIXEL_1080.items():
        got1080 = SP.P(name, f1080)
        got4k = SP.P(name, f4k)
        if isinstance(val, int):
            ok1080 = got1080 == val
            ok4k = got4k == val * 2
        else:
            ok1080 = tuple(got1080) == tuple(val)
            ok4k = tuple(got4k) == tuple(v * 2 for v in val)
        if not (ok1080 and ok4k):
            bad.append((name, val, got1080, got4k))
    check(not bad, f"{len(SP.PIXEL_1080)} 条参数 1080=原值 且 4K=×2（异常 {bad[:2]}）")

    print("  ③ 抽查几条与 M7A 源码一致的已知值")
    check(SP.P("f_icon_box", f1080) == (1078, 595, 37, 37), "F 图标框 @1080 = (1078,595,37,37)")
    check(SP.P("f_icon_box", f4k) == (2156, 1190, 74, 74), "F 图标框 @4K = (2156,1190,74,74)")
    check(SP.P("click_option1", f4k) == (3270, 1476), "事件选项确认点 @4K = (3270,1476)")
    check(SP.P("area_line_box", f4k) == (100, 700, 6, 70), "区域行框 @4K = (100,700,6,70)")
    check(SP.P("stage_line_box", f4k) == (114, 30, 520, 54), "阶段行框 @4K = (114,30,520,54)")

    print("  ④ 比例式裁剪不换算（与分辨率无关）")
    r = SP.crop_of("stage_line")
    check(abs(r[0] - 57 / 1920) < 1e-9 and abs(r[3] - 27 / 1080) < 1e-9,
          f"crop_of(stage_line) = {tuple(round(v, 4) for v in r)}")
    r2 = SP.crop_of("f_icon")
    check(abs(r2[0] - 1078 / 1920) < 1e-9 and abs(r2[2] - 37 / 1920) < 1e-9,
          f"crop_of(f_icon) = {tuple(round(v, 4) for v in r2)}")

    print("  ⑤ crop_px：像素框 → 比例，两条通路一致")
    c1080 = SP.crop_px("f_icon_box", f1080)
    c4k = SP.crop_px("f_icon_box", f4k)
    check(all(abs(a - b) < 1e-6 for a, b in zip(c1080, c4k)),
          f"同一框在 1080/4K 上算出同一比例：{tuple(round(v,4) for v in c1080)}")

    print()
    if FAIL:
        print(f"  结果：FAIL（{len(FAIL)} 项）")
        return 1
    print(f"  结果：PASS（{len(SP.PIXEL_1080)} 条参数 ×2 规则、{len(SP.CROP_RATIO)} 条比例裁剪）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
