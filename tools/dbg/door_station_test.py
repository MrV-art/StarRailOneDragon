"""出区机制离线测试：**随意门标签识别 / 站点选择 / 转视角标定**。

对应 2026-11-26 02:0x 的三条实机结论（全部已在实机走通 2/13 → 3/13）：

1. 转视角必须用 **SendInput 相对位移**（``auto.drag_mouse`` 绝对坐标返回 True 但不转）；
2. 出口是**粉色「随意门」**，F 提示标签直接写着「随意门」—— 比 YOLO 门框可靠；
3. 进门后是「选择下一站 / 选择一张站点卡」，点卡 + 确定才推进阶段。

本测试用真实帧（``fixtures/station_select_1080p``）验证 OCR 判据，打桩验证动作序列。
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
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def main() -> int:
    import cv2

    print("=" * 66)
    print("出区机制离线测试（随意门标签 / 站点选择 / 转视角标定）")
    print("=" * 66)

    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner

    # ---- 1) 标签判定 ----
    print("\n[1] 「随意门」标签判定")
    check(runner._is_random_door_label("随意门") is True, "「随意门」⇒ True")
    check(runner._is_random_door_label("造物调试台") is False, "「造物调试台」⇒ False")
    check(runner._is_random_door_label("事件") is False, "「事件」⇒ False")
    check(runner._is_random_door_label("") is False, "空标签 ⇒ False")

    # ---- 2) 站点选择界面识别（真实帧）----
    print("\n[2] 站点选择界面识别（真实帧 OCR）")
    station = HERE / "fixtures_ui" / "station_select_1080p" / "frame.png"
    img = cv2.imread(str(station))
    check(img is not None, f"站点选择帧存在（{station.name}）")
    if img is not None:
        auto._set_screenshot_for_test(img, pos=(0, 0))
        got = runner._is_station_select()
        check(got is True, f"站点选择帧 ⇒ True（实得 {got}）")

    plaza = cv2.imread(str(HERE / "fixtures" / "4k_plaza_q0" / "frame.png"))
    if plaza is not None:
        auto._set_screenshot_for_test(plaza, pos=(0, 0))
        got2 = runner._is_station_select()
        check(got2 is False, f"普通局内帧 ⇒ False（实得 {got2}）")

    # ---- 2.5) 视觉找「随意门」（远距离；近景靠 F 标签兜底）----
    print("\n[2.5] 视觉找门（多尺度模板）")
    cases = [
        ("门在远处 ⇒ 命中", HERE / "fixtures_ui" / "random_door_far" / "frame.png", True),
        ("刚打完战斗 ⇒ 无", HERE / "fixtures_ui" / "no_random_door" / "frame.png", False),
        ("铸造广场 ⇒ 无", HERE / "fixtures" / "4k_plaza_q0" / "frame.png", False),
    ]
    for name, path, want in cases:
        fi = cv2.imread(str(path))
        if fi is None:
            check(False, f"{name}（帧读取失败）")
            continue
        auto._set_screenshot_for_test(fi, pos=(0, 0))
        got_box = runner._find_random_door_visual()
        check((got_box is not None) == want, f"{name}: {got_box}")
    check(runner.RANDOM_DOOR_SCORE <= 0.7, f"阈值 {runner.RANDOM_DOOR_SCORE} 合理（不太严）")

    # ---- 3) 站点选择动作序列：点卡 + 确定 ----
    print("\n[3] 站点选择动作序列（打桩）")
    clicks: list[tuple] = []
    orig_click = auto.click_element_with_pos
    auto.click_element_with_pos = lambda c, offset=None: clicks.append(c)
    try:
        runner._pick_station(prefer=("战斗",))
    finally:
        auto.click_element_with_pos = orig_click
    check(len(clicks) == 2, f"点了 2 次（卡片 + 确定），实得 {len(clicks)}")
    if len(clicks) == 2:
        card_cx = (clicks[0][0][0] + clicks[0][1][0]) // 2
        conf_cx = (clicks[1][0][0] + clicks[1][1][0]) // 2
        check(card_cx == runner.STATION_CARD_POINTS["战斗"][0],
              f"① 点的是「战斗」卡（cx={card_cx}）")
        check(conf_cx == runner.STATION_CONFIRM[0],
              f"② 点的是「确定」（cx={conf_cx}）")

    # ---- 4) 转视角标定：ratio → 相对位移像素 ----
    print("\n[4] _turn_camera 标定（相对位移像素）")
    got_px: list[int] = []
    orig_rel = runner._rel_drag
    runner._rel_drag = lambda dx, dy=0, steps=30: got_px.append(dx)
    try:
        for ratio in (0.24, 0.62, 1.0, -1.0):
            runner._turn_camera(ratio)
    finally:
        runner._rel_drag = orig_rel
    want = [int(r * 120.0 * runner._REL_PX_PER_DEG) for r in (0.24, 0.62, 1.0, -1.0)]
    check(got_px == want, f"比例→像素映射正确：{got_px}（期望 {want}）")
    check(got_px[2] == int(120 * runner._REL_PX_PER_DEG),
          f"1.0 ⇒ 120° ⇒ {got_px[2]}px（标定 {runner._REL_PX_PER_DEG}px/度）")

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（随意门标签 / 站点选择 / 转视角标定 均正确）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
