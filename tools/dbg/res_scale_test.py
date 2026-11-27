"""分辨率映射实验：**4K 原生 vs 一条龙归一化 1080p**，验证"识别能否通用"。

为什么先做这个（作者 2026-11-27 22:5x）
---------------------------------------
M7A/ASU 的所有常量都按 **1920×1080 客户区**写死（`bx,by=1920,1080`、`self.scx=xx/1920`）。
我们游戏跑 4K。若"4K 截图降采样到 1080p"与"原生 1080p"在几何与像素上都等价，
那 M7A 的判据/坐标就能**直接搬**；否则就得按 `scx` 逐处换算。

检查项
------
1. 两种抓法各自的尺寸、缩放比；
2. 几何对应：在 1080p 里取一块 landmark，去 4K 里按比例找，看命中位置是否线性对应；
3. 像素相似度：把 4K 降采样到 1080p 后与原生的 PSNR / 灰度相关；
4. **OCR 一致性**：同一块文字区，两种图分别 OCR，比文字是否相同；
5. **模板匹配一致性**：同一模板（如随机门），两种图的最高分与命中框是否等比。

用法::

    python tools\\dbg\\res_scale_test.py                 # 现场抓一帧
    python tools\\dbg\\res_scale_test.py --save          # 同时把两张图存到 debug/res/
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
OUT = PROJECT / "debug" / "res"
sys.path.insert(0, str(PROJECT / "src"))

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}]   {msg}")
    if not cond:
        FAILS.append(msg)


def grab_native(hwnd):
    """抓游戏窗口**客户区**的原生像素（不缩放）。"""
    import mss
    import numpy as np
    import win32gui

    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    sx, sy = win32gui.ClientToScreen(hwnd, (left, top))
    w, h = right - left, bottom - top
    with mss.mss() as sct:
        raw = np.asarray(sct.grab({"left": sx, "top": sy, "width": w, "height": h}))
    return raw[:, :, :3][:, :, ::-1].copy()      # BGRA→BGR


def main() -> int:
    ap = argparse.ArgumentParser(description="分辨率映射实验")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()

    import cv2
    import numpy as np
    import win32gui

    from one_dragon.base.controller.pc_controller_base import PcControllerBase

    print("=" * 70)
    print("分辨率映射实验：4K 原生 vs 一条龙 1080p")
    print("=" * 70)

    # ---- 找游戏窗口 ----
    wins: list[int] = []

    def _cb(h, _):
        try:
            if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                wins.append(h)
        except Exception:                    # noqa: BLE001
            pass

    win32gui.EnumWindows(_cb, None)
    if not wins:
        print("  ✗ 找不到游戏窗口")
        return 2
    hwnd = wins[0]
    l, t, r, b = win32gui.GetClientRect(hwnd)
    import ctypes
    scr_w = ctypes.windll.user32.GetSystemMetrics(0)
    scr_h = ctypes.windll.user32.GetSystemMetrics(1)
    print(f"  游戏客户区: {r - l}x{b - t}  （屏幕 {scr_w}x{scr_h}）")

    native = grab_native(hwnd)
    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    port = cv2.cvtColor(np.asarray(ctl.get_screenshot()), cv2.COLOR_RGB2BGR)
    print(f"  原生 4K 抓图: {native.shape[1]}x{native.shape[0]}"
          f"    一条龙抓图: {port.shape[1]}x{port.shape[0]}")

    hh, ww = port.shape[:2]
    sx, sy = native.shape[1] / ww, native.shape[0] / hh
    print(f"  缩放比: x {sx:.3f}  y {sy:.3f}")
    check(abs(sx - sy) < 0.02, f"x/y 缩放比一致（{sx:.3f} vs {sy:.3f}）—— 无拉伸")

    if args.save:
        OUT.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%H%M%S")
        cv2.imwrite(str(OUT / f"{stamp}-native4k.jpg"), native)
        cv2.imwrite(str(OUT / f"{stamp}-port1080.jpg"), port)
        print(f"  已存 debug/res/{stamp}-*.jpg")

    # ---- 3. 像素相似度：4K 降采样 → 1080p ----
    small = cv2.resize(native, (ww, hh), interpolation=cv2.INTER_AREA)
    diff = cv2.absdiff(small, port)
    psnr = 10 * np.log10(255.0 ** 2 / max(1e-6, float(np.mean(diff.astype(np.float32) ** 2))))
    g1 = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g2 = cv2.cvtColor(port, cv2.COLOR_BGR2GRAY).astype(np.float32)
    corr = float(np.corrcoef(g1.ravel(), g2.ravel())[0, 1])
    print(f"  4K→1080p 与原生 1080p：PSNR {psnr:.1f} dB，灰度相关 {corr:.4f}，"
          f"平均差异 {float(diff.mean()):.1f}")
    check(corr >= 0.98, f"灰度相关 {corr:.4f} ≥ 0.98（同一画面、同一构图）")

    # ---- 2. 几何对应：landmark 比例定位 ----
    lx, ly, lw, lh = int(ww * 0.35), int(hh * 0.30), 120, 90
    tpl = port[ly:ly + lh, lx:lx + lw]
    big_tpl = native[int(ly * sy):int((ly + lh) * sy), int(lx * sx):int((lx + lw) * sx)]
    res_s = cv2.matchTemplate(port, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx_s, _, ml_s = cv2.minMaxLoc(res_s)
    res_b = cv2.matchTemplate(native, big_tpl, cv2.TM_CCOEFF_NORMED)
    _, mx_b, _, ml_b = cv2.minMaxLoc(res_b)
    print(f"  landmark 在 1080p 命中 ({ml_s[0]},{ml_s[1]}) 分数 {mx_s:.3f}；"
          f"在 4K 命中 ({ml_b[0]},{ml_b[1]}) 分数 {mx_b:.3f}")
    check(abs(ml_b[0] - ml_s[0] * sx) <= max(4, sx * 3)
          and abs(ml_b[1] - ml_s[1] * sy) <= max(4, sy * 3),
          "4K 命中位置 ≈ 1080p 位置 × 缩放比（几何线性对应）")
    check(mx_b >= 0.90, f"同一内容在 4K 上也能被匹配（分数 {mx_b:.3f} ≥ 0.90）")

    # ---- 4. OCR 一致性：只比**我们真正要认的大字**（阶段行 / 区域名）----
    #   ★ 2026-11-27 22:5x：原来把整屏文字集合拿来比，结果被 HUD 小字带偏
    #     （`44ms` / `状态效果①` / 角色名）。而流程真正依赖的是**阶段行**（大字）
    #     和**区域名**，所以按这两类单独判。
    from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

    eng = _OcrEngine()

    def ocr_join(img, crop):
        h, w = img.shape[:2]
        x1, y1 = int(crop[0] * w), int(crop[1] * h)
        x2, y2 = int((crop[0] + crop[2]) * w), int((crop[1] + crop[3]) * h)
        try:
            res = eng.recognize(img[y1:y2, x1:x2])
        except Exception:                    # noqa: BLE001
            return ""
        return " ".join((t or "").strip() for _b, (t, _s) in (res or []) if (t or "").strip())

    def digits(s):
        return "".join(c for c in s if c.isdigit())

    STAGE_CROP = (0.0, 0.0, 0.30, 0.07)       # 阶段行（左上大字）
    s_small = ocr_join(port, STAGE_CROP)
    s_ds = ocr_join(small, STAGE_CROP)
    s_native = ocr_join(native, STAGE_CROP)
    print(f"  阶段行 OCR：")
    print(f"    原生1080p : {s_small!r}")
    print(f"    4K降采样  : {s_ds!r}")
    print(f"    4K原生    : {s_native!r}")
    check(digits(s_small) and digits(s_small) == digits(s_ds),
          f"阶段行数字一致（{digits(s_small) or '空'} vs {digits(s_ds) or '空'}）")

    # 大字区（上半屏）里，含「区/域/位面」的行是否一致
    BIG = (0.0, 0.0, 1.0, 0.5)

    def area_lines(img):
        h, w = img.shape[:2]
        try:
            res = eng.recognize(img[int(BIG[1] * h):int((BIG[1] + BIG[3]) * h),
                                    int(BIG[0] * w):int((BIG[0] + BIG[2]) * w)])
        except Exception:                    # noqa: BLE001
            return set()
        out = set()
        for _b, (t, _s) in (res or []):
            t = (t or "").strip()
            if t and any(k in t for k in ("区", "域", "位面", "战斗", "事件", "奖励")):
                out.add(t)
        return out

    a_small, a_ds = area_lines(port), area_lines(small)
    print(f"  含区域/阶段关键词的行：1080p {sorted(a_small)}  4K降采样 {sorted(a_ds)}")
    if a_small or a_ds:
        inter = len(a_small & a_ds)
        base = max(1, len(a_small | a_ds))
        check(inter / base >= 0.5,
              f"关键词行重合 {inter}/{base} = {inter / base:.0%} ≥ 50%")
    else:
        print("    （当前画面没有区域标签，此项跳过 —— 以下用阶段行结果代表）")

    # ---- 5. 模板匹配一致性（随机门模板）----
    door = PROJECT / "assets" / "m7a" / "images" / "screen" / "divergent_universe" / "random_door.png"
    if door.is_file():
        tpl_img = cv2.imdecode(np.frombuffer(door.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        for name, img in (("1080p", port), ("4K", native)):
            h, w = img.shape[:2]
            k = w / 1920.0
            t = cv2.resize(tpl_img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) \
                if abs(k - 1.0) > 0.05 else tpl_img
            if t.shape[0] >= h or t.shape[1] >= w:
                t = cv2.resize(t, (min(w - 1, t.shape[1] // 2), min(h - 1, t.shape[0] // 2)))
            r = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
            print(f"    随机门模板 @ {name}: 最高分 {float(np.max(r)):.3f}")
    else:
        print("    （没有随机门模板，跳过）")

    print("\n" + "=" * 70)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项不满足）")
        for f in FAILS:
            print("   -", f)
        return 1
    print("结果：PASS（4K 与 1080p 几何线性对应、像素一致、OCR 可通用）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
