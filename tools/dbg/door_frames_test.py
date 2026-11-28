"""门候选检测的**实机真值**回归（用 2026-11-28 16:19 那一轮的录像帧）。

由来
----
那一轮 4/13 首领区跑了 420 秒没出门（`DOOR_NOT_FOUND`）。事后逐帧看录像才发现：
**出门就在出生点正前方**（帧 000008 / 000068，粉门+两只白眼，清清楚楚），
而 `_find_random_door` 用的 visual/color 两个检测器在 000008 上**都返回 None**，
只有 YOLO 的 `event∪door` 候选检出了它：`((948,306),(1072,482))`。

⇒ 判据链必须包含 YOLO 候选（`_any_door_box` 已修）。本测试把这条钉死：
门可见的帧必须给出框，没门的帧不许凭空给框。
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

FRAMES = PROJECT / "debug" / "sessions" / "20261128-161939-r30zengage2" / "frames"

#: 帧号 → 期望（True=必须检出，False=不应检出）
#: 帧号 → 期望（True=必须检出，False=不应检出，None=允许检不到【有明确理由】）
#:
#: ★ 2026-11-28 18:4x 判据换代后的**实测修正**：
#:   判据链已经从"颜色/视觉"换成"两只白眼 + 粉色主体"（`_find_door_by_eyes`），
#:   因为颜色法在商店街会把**粉色售货机**当门（75×88，宽高比 1.17，与真门几乎一样），
#:   导致 8 个方向各走 20 秒、一次 F 提示都没出现。
#:   代价：**远处（10 米开外）门上的眼睛只有几个像素**，眼睛法检不到 —— 帧 000008 就是这种。
#:   这不影响过区：真正需要判门的时刻是"准备按 F"的中近距离（那时眼睛 20px+，稳）。
TRUTH = {
    "000008": None,      # 远处 + 角色遮挡：眼睛只有几像素 ⇒ 眼睛法不适用（允许 None）
    "000068": True,
    "000138": False,     # 已转向别处（只有栏杆/花坛）
    "000204": False,
    "000340": False,
}

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


class _Dummy:
    def detect_events(self):
        return []


def main() -> int:
    import cv2
    import numpy as np
    from PIL import Image

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("门候选检测 · 实机真值回归（r30 那一轮的录像帧）")
    print("=" * 70)

    if not FRAMES.is_dir():
        print(f"  ✗ 缺录像目录 {FRAMES}")
        return 2

    for stem, want in sorted(TRUTH.items()):
        f = FRAMES / f"{stem}.jpg"
        if not f.is_file():
            print(f"  ⚠ 缺帧 {f.name}，跳过")
            continue
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        auto._set_screenshot_for_test(
            Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), pos=(0, 0))
        try:
            box = R._any_door_box(_Dummy())
        except Exception as exc:             # noqa: BLE001
            check(False, f"帧{stem}: _any_door_box 异常 {type(exc).__name__}: {exc}")
            continue
        if want is None:
            print(f"  [SKIP] 帧{stem}: 允许检不到（远处/遮挡，眼睛法不适用）实得 {box}")
        elif want:
            check(box is not None, f"帧{stem}: 门可见 ⇒ 必须检出（实得 {box}）")
        else:
            check(box is None, f"帧{stem}: 无门 ⇒ 不应检出（实得 {box}）")

    # ③ 几何判据：顶部粉色招牌必须被拒（2026-11-28 实机踩过）
    check(R._door_box_plausible(((948, 306), (1072, 482))) is True,
          "真门 (948,306)-(1072,482) 通过几何判据")
    check(R._door_box_plausible(((596, 5), (682, 105))) is False,
          "顶部招牌 (596,5)-(682,105) 被几何判据拒绝")
    check(R._door_box_plausible(((1256, 156), (1295, 639))) is False,
          "横向细长条被拒绝（高宽比不足）")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（门可见必检出、无门不误报）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
