"""指路箭头检测的离线回归（用历史帧，不碰游戏）。

判据来自实机裁切（`debug/arrows/manual_crops.png`）：箭头是青色 ▸▸▸，
在 `020005_to_door.png` 里占 `((616,233),(797,319))` 左右；`020054_enter_door.png`
是门前特写，**没有**箭头（那里只有门与边框的青色，不应被判成箭头组）。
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
sys.path.insert(0, str(HERE))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    import cv2
    import numpy as np

    from arrow_detect import detect_arrows

    def load(rel: str):
        p = PROJECT / "debug" / "probe" / rel
        if not p.is_file():
            return None
        return cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)

    print("=" * 66)
    print("指路箭头检测回归（历史帧）")
    print("=" * 66)

    # ① 有箭头的帧：最大的组应该落在已知箭头位置附近
    img = load("020005_to_door.png")
    if img is None:
        print("  ⚠ 缺少 020005_to_door.png，跳过")
    else:
        hits = detect_arrows(img)
        check(bool(hits), f"020005_to_door: 检出了 {len(hits)} 组")
        if hits:
            (x1, y1), (x2, y2) = hits[0]["box"]
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            check(560 <= cx <= 860 and 200 <= cy <= 360,
                  f"最大组中心 ({cx:.0f},{cy:.0f}) 落在已知箭头区 (560~860, 200~360)")
            check(hits[0]["count"] >= 2, f"最大组箭头数 {hits[0]['count']} ≥ 2")

    # ② 另一帧带箭头的：015950_turn_right
    img2 = load("015950_turn_right.png")
    if img2 is not None:
        hits2 = detect_arrows(img2)
        check(bool(hits2), f"015950_turn_right: 检出 {len(hits2)} 组")

    # ③ 门前特写：不该报出"大箭头组"
    img3 = load("020054_enter_door.png")
    if img3 is not None:
        hits3 = detect_arrows(img3)
        big = [h for h in hits3 if h["area"] >= 800 and h["count"] >= 2]
        check(not big, f"020054_enter_door（门前特写）不应出现大箭头组（实得 {len(big)}）")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（有箭头的帧能检出、门前特写不误报）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
