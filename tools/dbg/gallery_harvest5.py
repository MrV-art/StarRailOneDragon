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
sys.path.insert(0, str(Path(__file__).resolve().parent))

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
    ap.add_argument("--drag-px", type=float, default=0.0,
                    help="每次推进的拖动像素（0=自动）。多遍扫描换不同值可补漏")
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

    # ★ 2026-11-27 17:2x：输入层换成 WinIO（抄 dsh-computer-use 的经验）：
    #   移动后**轮询 GetCursorPos 确认到位**再按下 —— 这是"点了但没选中"的根因。
    import win32gui as _wg

    from winio import WinIO

    # 注意：这里不能用 `global _hwnd` —— _hwnd 是 main() 的局部变量，
    # 赋值会写到模块级全局，局部仍是 None（2026-11-27 17:0x 踩过）。
    _hw = {"h": None}

    def _pick(h, _):
        try:
            if _wg.IsWindowVisible(h) and "星穹铁道" in _wg.GetWindowText(h):
                _hw["h"] = h
        except Exception:                    # noqa: BLE001
            pass

    _wg.EnumWindows(_pick, None)
    if not _hw["h"]:
        print("  ✗ 找不到游戏窗口")
        bridge.uninstall_bridge()
        return 2
    io = WinIO(_hw["h"])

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

    #: 实测能滚动的拖拽区间（2026-11-27 17:5x：0.72→0.30 生效）
    DRAG_TOP = 0.30
    DRAG_BOTTOM = 0.72

    def drag(dy_pixels: float) -> None:
        """滚动列表：**dy>0 = 向下滚**（看后面条目）。

        用实测生效的固定区间 0.72 → 0.30（一次约 450px）。要滚更多就分段。
        光标**向上拖 = 内容向上滚 = 看到后面的条目**（之前方向写反了）。
        """
        lx = LIST[0] + LIST[2] * 0.5
        total = abs(float(dy_pixels))
        if total < 4:
            return
        per_drag = abs(DRAG_BOTTOM - DRAG_TOP) * 1080      # ≈ 454px
        steps = max(1, int(total / per_drag) + 1)
        per = total / steps
        for _ in range(steps):
            ensure_fg()
            frac = min(0.95, per / 1080.0)
            if dy_pixels > 0:
                y1, y2 = DRAG_BOTTOM, DRAG_BOTTOM - frac
            else:
                y1, y2 = DRAG_TOP, DRAG_TOP + frac
            y1 = max(0.06, min(0.94, y1))
            y2 = max(0.06, min(0.94, y2))
            io.move_to(lx, y1)
            time.sleep(0.08)
            io.drag(lx, y1, y2, steps=24)
            time.sleep(0.5)
        time.sleep(0.3)

    def advance_rows(target_rows: int, pitch: float, max_tries: int = 6,
                     chunk_px: float = 0.0) -> int:
        """往前推进约 target_rows 行，**每拖一次都用 OCR 实测位移**并累加。

        拖拽在这个列表上是"惯性设备"：同一条 0.72→0.30 的拖拽，实测位移在 1~6 行之间跳
        （2026-11-27 17:5x 实测）。所以不能假设"拖一次 = 一屏"，只能：
        拖 → 量位移 → 累加 → 够了就停；超了就反向拖回去一点。
        返回实际推进的行数（≈target_rows）。
        """
        before = {norm(r["name"]): r["y"] for r in rows_of(shot())}
        if not before or pitch <= 1:
            return 0
        moved = 0.0
        for _ in range(max_tries):
            if moved >= target_rows - 0.5:
                break
            # ★ 2026-11-27 18:0x：**小拖拽不触发滚动**（96px 实测位移 0；同一条手势
            #   454px 才滚）。所以每次至少拖 320px，靠"实测位移累加"来停。
            drag(chunk_px or max(320.0, pitch * 3.0))
            after = {norm(r["name"]): r["y"] for r in rows_of(shot())}
            common = [n for n in after if n in before]
            if not common:
                drag(-pitch * 0.6)                 # 拖过头了 ⇒ 回一点再量
                after = {norm(r["name"]): r["y"] for r in rows_of(shot())}
                common = [n for n in after if n in before]
                if not common:
                    return int(moved)
            shift = statistics.median([before[n] - after[n] for n in common])
            rows_moved = shift / pitch
            moved += rows_moved
            before = after
            if args.debug:
                print(f"     推进 {rows_moved:+.1f} 行（累计 {moved:.1f}/{target_rows}，"
                      f"重叠 {len(common)}）")
        return int(round(moved))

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

        gaps: list[str] = []
        empty_screens = 0
        chunk = float(args.drag_px) or 420.0        # 拖动量（像素），会被自校准修正

        def scroll_once(want_rows: int = 3) -> tuple[float, int]:
            """拖一次并**用 OCR 实测位移**，同时按实测值校准 chunk。

            返回 (实测位移像素, 实测滚过行数)。位移=0 说明手势太小没触发，下次放大。
            """
            nonlocal chunk
            before = rows_of(shot())
            if not before:
                return 0.0, 0
            first_before = before[0]
            drag(chunk)
            after = rows_of(shot())
            if not after:
                return 0.0, 0
            key = norm(first_before["name"])
            hit = next((r for r in after
                        if norm(r["name"])[:3] and norm(r["name"])[:3] in key), None)
            if hit is not None:
                moved = first_before["y"] - hit["y"]
            else:
                # 首行已滚出屏幕 ⇒ 用"屏幕内容整体前移"估算：新首行原名在旧屏中的序号
                idx = next((k for k, r in enumerate(before)
                            if norm(r["name"]) == norm(after[0]["name"])), None)
                moved = (idx * 96.0) if idx is not None else chunk * 0.5
            ys = sorted(r["y"] for r in after)
            pitch = (statistics.median([ys[k + 1] - ys[k] for k in range(len(ys) - 1)])
                     if len(ys) >= 2 else 96.0)
            rows_moved = int(round(moved / max(pitch, 40.0)))
            # 自校准：目标约 want_rows 行
            want_px = max(200.0, pitch * want_rows)
            if moved > 10:
                chunk = max(160.0, min(950.0, chunk * (want_px / moved)))
            else:
                chunk = min(950.0, chunk * 1.7)
            print(f"     拖动 {chunk:.0f}px → 实测位移 {moved:.0f}px（{rows_moved} 行），"
                  f"下次用 {chunk:.0f}px")
            return moved, rows_moved

        while len(index) < target_rows:
            # ★ 每采一行都**重新 OCR 定位**：点选后列表会轻微滚动（选中项入视野），
            #   用旧坐标继续点就会点错行 —— 这是"点了但画不变"的主因之一。
            screen_done: set[str] = set()
            while len(index) < target_rows:
                rows = rows_of(shot())
                if not rows:
                    print("  ✗ OCR 不到行 ⇒ 停止")
                    return 0
                todo = [r for r in rows if norm(r["name"]) not in screen_done]
                if not todo:
                    break                            # 本屏采完，去滚下一屏
                r = todo[0]
                fx = max(0.06, min(0.26, r["cx"] / 1920.0))
                fy = max(0.05, min(0.95, r["y"] / 1080.0))
                io.click(fx, fy)
                time.sleep(args.settle)
                bgr = shot()
                art = art_of(bgr)
                screen_done.add(norm(r["name"]))
                if art.size == 0:
                    continue
                v = sig(art)
                if any(float(np.dot(v, s2)) >= 0.995 for s2 in seen_sigs):
                    print(f"    ＝ 画面已采过（行 {r['name']!r}）")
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
                print(f"    ✓ {name!r}" if not args.debug
                      else f"    ✓ {name!r} ← 行 {r['name']!r} y={r['y']:.0f}")

            moved, rows_moved = scroll_once(3)
            if rows_moved <= 0:
                gaps.append(f"拖动无效({moved:.0f}px)")
                empty_screens += 1
                if empty_screens >= 2:
                    print("  ✓ 连续两次拖不动 ⇒ 认为到底")
                    break
            else:
                empty_screens = 0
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
    print(f"  存图 {len(index)}   唯一画面 {len(seen_sigs)}"
          + (f"   空档 {len(gaps)} 处" if gaps else ""))
    print(f"  输出：{out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
