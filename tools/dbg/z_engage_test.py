"""开怪判据（底部「Z」模板）与"战术退出归位"的离线回归。

真值来源
--------
* Z 模板：M7A `diver.py:1126` —— `check("divergent/z", 0.5771, 0.9546, mask="mask_z", 0.96)`；
  模板本体 `assets/m7a/asud/imgs/divergent/z.jpg`（20×24），遮罩 `mask_z.jpg`（310×40）。
* 战术退出：M7A `portal_opening_days` 开头 —— `position_reloaded==0` 时先暂离重进，
  并自注「使角色面对下一层入口」；上限 `max_position_reload=6`。

本测试锁住：
1. 模板文件在位（构建脚本复制过）；
2. 普通局内帧上 `_check_divergent_z()` 返回 **False**（不误报）；
3. `Z_CENTER` 落在**画面底部**（y>0.9）——这是"看底部而不是看顶部"这条教训的直接断言；
4. `_orientation_reload` 的**每区域只触发一次** + 上限 6 的语义。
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
    print("开怪判据（Z 模板）+ 战术退出归位 离线回归")
    print("=" * 70)

    # ① 模板与遮罩在位
    z = PROJECT / "assets" / "m7a" / "asud" / "imgs" / "divergent" / "z.jpg"
    mask = PROJECT / "assets" / "m7a" / "asud" / "imgs" / "mask_z.jpg"
    check(z.is_file(), f"Z 模板存在（{z.relative_to(PROJECT)}）")
    check(mask.is_file(), f"mask_z 存在（{mask.relative_to(PROJECT)}）")

    # ①.5 模板路径必须能被 compat 解析到真实文件（2026-11-28 实机踩过"双拼路径"）
    from sr_od.app.div_uni.m7a_compat import paths as compat_paths

    rel = R.Z_TEMPLATE
    check(rel.startswith("./assets/"), f"Z_TEMPLATE 走 compat 约定（实得 {rel}）")
    check("/m7a/" not in rel, "Z_TEMPLATE 里不再重复写 m7a（否则拼成 assets/m7a/m7a/…）")
    resolved = compat_paths.M7A_ASSETS_ROOT / rel[len("./assets/"):]
    check(resolved.is_file(), f"解析后真实存在：{resolved}")

    # ② 坐标必须落在底部（M7A 看底部，我们曾错看顶部）
    cx, cy = R.Z_CENTER
    check(cy > 0.9, f"Z 匹配中心 y={cy} 落在画面底部（>0.9）")
    check(abs(cx - 0.5) < 0.15, f"Z 匹配中心 x={cx} 靠近画面中部")

    # ③ 普通帧不误报
    from sr_od.app.div_uni.m7a_compat import auto

    frames_dir = PROJECT / "debug" / "sessions" / "20261128-082808-r27unify" / "frames"
    tested = 0
    for n in (3, 6, 10, 13, 14):
        f = frames_dir / f"{n:06d}.jpg"
        if not f.is_file():
            continue
        bgr = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            continue
        from PIL import Image

        auto._set_screenshot_for_test(
            Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)), pos=(0, 0))
        got = R._check_divergent_z()
        check(got is False, f"帧{n}: _check_divergent_z=False（实得 {got}）")
        tested += 1
    if tested == 0:
        print("  ⚠ 没有可用帧，跳过 ③")

    # ⑤ 战术退出归位：每区域只触发一次 + 上限 6
    calls = {"n": 0}

    orig = (R._our_re_enter, R._stage_text)
    try:
        R._our_re_enter = lambda _self, timeout=120.0: (calls.__setitem__("n", calls["n"] + 1) or True)

        class Fake:
            pass

        self = Fake()
        stage = {"v": "(1/13)第一位面-战斗"}
        R._stage_text = lambda: stage["v"]

        first = R._orientation_reload(self)
        second = R._orientation_reload(self)
        check(first is True and second is False,
              f"同一区域只归位一次（first={first}, second={second}, 调用 {calls['n']} 次）")

        # 换 6 个新区域 ⇒ 第 7 个不再归位（上限 6）
        for i in range(7):
            stage["v"] = f"({i + 2}/13)第一位面-战斗"
            R._orientation_reload(self)
        check(calls["n"] == R.MAX_ORIENTATION_RELOAD,
              f"归位总次数被上限 {R.MAX_ORIENTATION_RELOAD} 截断（实得 {calls['n']}）")
    finally:
        R._our_re_enter, R._stage_text = orig

    # ⑤.5 归位的两个实机教训（2026-11-28 19:4x）
    import inspect as _ins

    _osrc = _ins.getsource(R._orientation_reload)
    check("ORIENT_SKIP_AFTER_RESET" in _osrc,
          "刚做过闭环重置 ⇒ 跳过归位（否则用户看到『进去又退出』）")
    check("_area_type = next((t for t in AREA_TYPES" in _osrc,
          "区域键去抖（OCR 标点/截断不再误触发归位）")
    # 行为验证：刚重置过 ⇒ 直接 False，且不做暂离
    _saved = (R._last_reset_at, R.time.monotonic)
    try:
        R._last_reset_at = 100.0
        R.time.monotonic = lambda: 150.0            # 50 秒前刚重置
        called = {"re": 0}
        _r = R._our_re_enter
        R._our_re_enter = lambda *a, **k: (called.__setitem__("re", called["re"] + 1) or True)
        try:
            class _S:
                pass
            got = R._orientation_reload(_S())
            check(got is False, f"重置后窗口内 ⇒ 不归位（实得 {got}）")
            check(called["re"] == 0, f"确实没做暂离重进（实得 {called['re']} 次）")
        finally:
            R._our_re_enter = _r
    finally:
        R._last_reset_at, R.time.monotonic = _saved

    # ⑥ 开怪成功判据（2026-11-28 实机误报：阶段行 None→'' 被当成"进战"）
    import inspect

    src = inspect.getsource(R._battle_engage_by_z)
    check("if key0 is not None and (k is None or k != key0):" in src,
          "开怪判据要求『之前看得到阶段行』才算变化")
    check("if k is None or (key0 is not None and k != key0):" not in src,
          "旧的误报判据（k is None 即成功）已移除")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        return 1
    print("结果：PASS（Z 在底部且不误报；归位每区域一次、上限 6）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
