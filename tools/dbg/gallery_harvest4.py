"""图鉴采集 v4：**行距闭环滚动**（不靠名字定位，靠 OCR 量出的行距）。

为什么要 v4（2026-11-27 17:0x）
-------------------------------
v3 用"按名字找目标行"来定位，OCR 差一个字就"定位不到"，于是空转、跳行。
改成：**只用 OCR 得到每行的 y，量出行距 pitch，采完一屏就滚 `pitch × (行数-2)`** ——
这样上一屏最后 2 行必然出现在下一屏开头（重叠 ≥2），不需要任何名字匹配就能连续推进。
名字只用于①显示 ②最后的重叠合理性打印。

配套三点（都有实测依据）：
1. **光标闭环拖拽**：`GetCursorPos` 读当前光标 → 夹进列表 → 分小步拖 → 拖完实测位移校验
   （作者 2026-11-27 建议；这样拖拽不可能溢出）。
2. **表头过滤**：`事件[101/128]` 的括号会被 OCR 吃掉（`事件11017128`），
   所以按"含 ≥4 位数字 / 含事件+数字 / 贴近列表顶端"三条一起滤。
3. **单击**（0.25s 内两次点击会被判成双击而取消选中），点后 1.2 秒再截图。

用法::

    python tools\\dbg\\gallery_harvest4.py --rows 16 --out assets\\du\\events_b
    python tools\\dbg\\gallery_harvest4.py --max-rows 200 --out assets\\du\\events_b
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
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
sys.path.insert(0, str(PROJECT / "src"))

LIST = (0.032, 0.145, 0.245, 0.70)   # 列表区（避开顶部表头与右侧滚动条）
ART = (0.545, 0.17, 0.315, 0.60)
TITLE = (0.44, 0.845, 0.34, 0.055)
HEADER_Y = LIST[1] + 0.02

_PUNCT = re.compile(r"[\s·・\-—–_（）()\[\]【】「」《》<>:：;；,，.。!！?？'\"“”]+")


def norm(s: str) -> str:
    return _PUNCT.sub("", (s or "").strip())


def safe(s: str) -> str:
    return (re.sub(r"[\\/:*?\"<>|\s]+", "_", s).strip("_") or "unnamed")[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description="图鉴采集 v4（行距闭环滚动）")
    ap.add_argument("--out", default="assets/du/events_b")
    ap.add_argument("--rows", type=int, default=0, help="目标行数（0=到列表底）")
    ap.add_argument("--max-rows", type=int, default=220)
    ap.add_argument("--settle", type=float, default=1.2)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

    out_dir = PROJECT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    target_rows = args.rows or args.max_rows

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)
    eng = _OcrEngine()

    # ---- 窗口/光标 ----
    def win_rect():
        import win32gui

        wins = []

        def _cb(h, _):
            try:
                if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                    wins.append(h)
            except Exception:                # noqa: BLE001
                pass

        win32gui.EnumWindows(_cb, None)
        return win32gui.GetWindowRect(wins[0]) if wins else (0, 0, 1920, 1080)

    def ensure_fg():
        import win32gui

        wins = []

        def _cb(h, _):
            try:
                if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                    wins.append(h)
            except Exception:                # noqa: BLE001
                pass

        win32gui.EnumWindows(_cb, None)
        if wins and win32gui.GetForegroundWindow() != wins[0]:
            try:
                win32gui.SetForegroundWindow(wins[0])
                time.sleep(0.2)
            except Exception:                # noqa: BLE001
                pass

    def cursor_frac():
        import ctypes
        from ctypes import wintypes

        left, top, right, bottom = win_rect()
        w, h = max(1, right - left), max(1, bottom - top)
        pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return None
        return ((pt.x - left) / w, (pt.y - top) / h)

    def drag(dy_pixels: float) -> None:
        """光标闭环拖拽（dy>0 向下滚）。分小步，每步实测光标位移。"""
        lx = LIST[0] + LIST[2] * 0.5
        ly_top, ly_bot = LIST[1] + 0.03, LIST[1] + LIST[3] - 0.03
        total = float(dy_pixels)
        if abs(total) < 3:
            return
        steps = max(1, int(abs(total) / 160) + 1)
        step = total / steps
        for _ in range(steps):
            ensure_fg()
            cur = cursor_frac()
            if cur is None:
                return
            fx, fy = cur
            if not (0.045 <= fx <= 0.30) or not (ly_top <= fy <= ly_bot):
                fy = min(max(fy, ly_top + 0.25), ly_bot - 0.25)
                auto.mouse_move(int(lx * 1920), int(fy * 1080))
                time.sleep(0.15)
                fx, fy = cursor_frac() or (lx, fy)
            ty = max(ly_top, min(ly_bot, fy + step / 1080.0))
            if abs(ty - fy) < 0.004:
                return
            auto.drag_mouse((fx, fy), (fx, ty), duration=0.6)
            time.sleep(0.4)
            got = cursor_frac()
            if got is not None and abs((got[1] - fy) * 1080 - (ty - fy) * 1080) > max(25, abs(step) * 0.5):
                auto.mouse_move(int(lx * 1920), int(((ly_top + ly_bot) / 2) * 1080))
                time.sleep(0.12)
        time.sleep(0.3)

    # ---- 取帧 / OCR ----
    def shot():
        ensure_fg()
        return cv2.cvtColor(np.asarray(ctl.get_screenshot()), cv2.COLOR_RGB2BGR)

    def rows_of(bgr):
        h, w = bgr.shape[:2]
        x1, y1 = int(LIST[0] * w), int(LIST[1] * h)
        x2, y2 = int((LIST[0] + LIST[2]) * w), int((LIST[1] + LIST[3]) * h)
        reg = bgr[y1:y2, x1:x2]
        variants = [("raw", reg, 1.0),
                    ("x2", cv2.resize(reg, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), 2.0)]
        cand = []
        for _n, img, sc in variants:
            try:
                res = eng.recognize(img)
            except Exception:                # noqa: BLE001
                continue
            for box, (text, score) in (res or []):
                t = (text or "").strip()
                if len(t) < 2:
                    continue
                if re.search(r"\d{4,}", t):            # 事件11017128 / 109天19小时
                    continue
                if "事件" in t and re.search(r"\d", t):
                    continue
                ys = [p[1] / sc + y1 for p in box]
                xs = [p[0] / sc + x1 for p in box]
                cy = sum(ys) / len(ys)
                if cy < HEADER_Y * 1080:
                    continue
                cand.append((cy, t, float(score), sum(xs) / len(xs)))
        cand.sort()
        merged = []
        for cy, t, sc, cx in cand:
            if merged and abs(merged[-1]["y"] - cy) <= 22:
                if sc > merged[-1]["score"]:
                    merged[-1].update({"name": t, "score": sc, "cx": cx})
                continue
            merged.append({"name": t, "y": cy, "score": sc, "cx": cx})
        return merged

    def title_of(bgr):
        auto._set_screenshot_for_test(bgr, pos=(0, 0))
        try:
            return (auto.get_single_line_text(crop=TITLE, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    def art_of(bgr):
        h, w = bgr.shape[:2]
        return bgr[int(ART[1] * h):int((ART[1] + ART[3]) * h),
                   int(ART[0] * w):int((ART[0] + ART[2]) * w)]

    def sig(art):
        g = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32)
        v = g.reshape(-1)
        v -= v.mean()
        n = float(np.linalg.norm(v)) or 1.0
        return (v / n)

    seen_sigs: list = []
    index: list[dict] = []
    try:
        # ---- 回顶 ----
        print("  先到列表顶部…")
        last = None
        for _ in range(20):
            here = [norm(r["name"]) for r in rows_of(shot())]
            if last is not None and set(here) == set(last):
                break
            last = here
            drag(-int(0.70 * 1080 * 0.9))
        print("  到位")

        prev_names: list[str] = []
        while len(index) < target_rows:
            rows = rows_of(shot())
            if not rows:
                print("  ✗ OCR 不到行 ⇒ 停止")
                break
            names = [norm(r["name"]) for r in rows]
            if prev_names:
                ov = len(set(prev_names) & set(names))
                print(f"  屏内 {len(rows)} 行，与上一屏重叠 {ov}{' ✓' if ov else ' ✗'}")
                if not ov:
                    print("  ✗ 无重叠 ⇒ 停止")
                    break

            captured_here = 0
            for r in rows:
                if len(index) >= target_rows:
                    break
                auto.click_element_with_pos(((r["cx"] - 40, r["y"] - 10),
                                              (r["cx"] + 40, r["y"] + 10)))
                time.sleep(args.settle)
                bgr = shot()
                art = art_of(bgr)
                if art.size == 0:
                    continue
                v = sig(art)
                dup = any(float(np.dot(v, s)) >= 0.995 for s in seen_sigs)
                if dup:
                    if args.debug:
                        print(f"    ＝ 已采过（{r['name']!r}）")
                    continue
                ttl = title_of(bgr)
                name = ttl or r["name"]
                ok, buf = cv2.imencode(".png", art)
                if not ok:
                    continue
                fname = f"{safe(name)}.png"
                (out_dir / fname).write_bytes(buf.tobytes())
                seen_sigs.append(v)
                index.append({"file": fname, "row": r["name"], "title": ttl,
                              "y": round(r["y"], 1)})
                captured_here += 1
                print(f"    ✓ {name!r}" if not args.debug
                      else f"    ✓ {name!r}（行名 {r['name']!r} y={r['y']:.0f}）")

            prev_names = names
            # ---- 按行距滚动：留 2 行重叠 ----
            if len(rows) >= 3:
                ys = sorted(r["y"] for r in rows)
                pitch = statistics.median([ys[i + 1] - ys[i] for i in range(len(ys) - 1)])
            else:
                pitch = 96.0
            step = max(60.0, pitch * max(1, len(rows) - 2))
            if args.debug:
                print(f"     行距 {pitch:.1f}px ⇒ 滚 {step:.0f}px")
            drag(step)
            after = [norm(r["name"]) for r in rows_of(shot())]
            if set(after) == set(names) and captured_here == 0:
                print("  ✓ 滚动后不变且本屏无新图 ⇒ 到底")
                break
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("harvest4 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        (out_dir / "index.json").write_text(json.dumps(
            {"saved": len(index), "items": index}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n  ---- 汇总 ----")
    print(f"  存图 {len(index)}   唯一画面 {len(seen_sigs)}")
    print(f"  输出：{out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
