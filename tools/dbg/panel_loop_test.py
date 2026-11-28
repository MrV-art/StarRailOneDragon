"""关面板闭环（`_dismiss_panel_verified`）的离线回归。

背景（作者 2026-11-28 16:0x 要求）
--------------------------------
「点空白关面板也闭环」。M7A 原码 `check_click_close()` **内部自己点空白并返回 True**，
所以闭环只能在**外面**加验证，绝不能改它的判据：

    做：check_click_close()                      ← 原码，True 表示"点过了"
    验：2 秒内「点击空白处关闭」消失 或 阶段行恢复
    否则：最多重试 tries 次（原来的实现点完就不管，"点了没关掉"会被默默漏掉）

本测试锁住四条语义：
1. 点一次就关掉 ⇒ True 且**不重复点击**；
2. 始终关不掉 ⇒ 重试到上限后 False（不许假装成功）；
3. **本来就没面板 ⇒ False**（不能误报"处理过"，否则主循环会跳过后续处理）；
4. 阶段行已恢复 ⇒ 视为关好（提示文字可能还没消失，但已经回到局内）。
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


class _Fake:
    """按脚本返回 check_click_close 的结果，并统计点击次数。"""

    def __init__(self, seq: list[bool]):
        self.seq = seq
        self.n = 0
        self.clicks = 0

    def check_click_close(self):
        self.clicks += 1
        v = self.seq[min(self.n, len(self.seq) - 1)]
        self.n += 1
        return v


def main() -> int:
    from sr_od.app.div_uni.m7a_port import runner as R

    print("=" * 70)
    print("关面板闭环（_dismiss_panel_verified）离线回归")
    print("=" * 70)

    orig = (R._panel_prompt_present, R._stage_text, R.time.sleep)
    try:
        R.time.sleep = lambda *_: None

        # ① 一次点掉 + 提示消失 ⇒ True，且只点一次
        R._panel_prompt_present = lambda: False
        R._stage_text = lambda: ""
        f1 = _Fake([True])
        ok1 = R._dismiss_panel_verified(f1, "t1", tries=2)
        check(ok1 is True, f"点一次就关掉 ⇒ True（实得 {ok1}）")
        check(f1.clicks == 1, f"不重复点击（实得 {f1.clicks} 次）")

        # ② 始终关不掉 ⇒ 重试到上限后 False
        R._panel_prompt_present = lambda: True
        f2 = _Fake([True, True, True])
        ok2 = R._dismiss_panel_verified(f2, "t2", tries=2)
        check(ok2 is False, f"始终关不掉 ⇒ False（实得 {ok2}）")
        check(f2.clicks == 2, f"按 tries 上限重试（实得 {f2.clicks} 次）")

        # ③ 没有面板 ⇒ False（不能误报"处理过"）
        R._panel_prompt_present = lambda: False
        f3 = _Fake([False])
        ok3 = R._dismiss_panel_verified(f3, "t3", tries=2)
        check(ok3 is False, f"没有面板时不算处理过（实得 {ok3}）")

        # ④ 阶段行恢复 ⇒ 视为关好
        R._panel_prompt_present = lambda: True
        R._stage_text = lambda: "（4/13）第一位面-首领"
        f4 = _Fake([True])
        ok4 = R._dismiss_panel_verified(f4, "t4", tries=2)
        check(ok4 is True, f"阶段行恢复 ⇒ 视为关好（实得 {ok4}）")
    finally:
        R._panel_prompt_present, R._stage_text, R.time.sleep = orig

    # ⑤ 真实帧上：提示文字检测只读、不抛异常
    frame = PROJECT / "debug" / "shots" / "150748-after_bless-clean.png"
    if frame.is_file():
        import cv2
        import numpy as np
        from PIL import Image

        from sr_od.app.div_uni.m7a_compat import auto

        bgr = cv2.imdecode(np.frombuffer(frame.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        auto._set_screenshot_for_test(
            Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), pos=(0, 0))
        try:
            got = R._panel_prompt_present()
            check(isinstance(got, bool), f"真实帧上返回 bool（实得 {got!r}）")
        except Exception as exc:             # noqa: BLE001
            check(False, f"_panel_prompt_present 异常：{type(exc).__name__}: {exc}")
    else:
        print("  ⚠ 缺面板截图，跳过 ⑤")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（一次点掉/重试上限/无面板不误报/阶段恢复 四条语义正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
