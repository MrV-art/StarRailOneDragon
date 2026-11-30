"""图鉴采集 v3：**OCR 投票 + 坐标闭环滚动**（按作者思路：识别出 → 拖到合适位置 → 再确认）。

相对 v2 的三个改变
------------------
1. **OCR 投票**：同一块列表区跑 3 种前处理（原图 / ×2 / CLAHE×2），
   按 y 聚类后每行取**分数最高**的那份文字 —— 专治 `门关月的焚烧`↔`门关的焚烧` 这种单字错、
   以及 `（`↔`(` 的标点差异（后者另有 normalize 兜底）。
2. **闭环滚动**：不再"随便拖一屏"。先 OCR 出目标行的 y，再按**像素差**拖到理想位置，
   拖完**重新 OCR 校验**该行是否到位；没到位就按误差再拖一次（最多 4 次）。
3. **点击后校验选区**：点完读底部标题，标题与目标行不一致 ⇒ 记一次"点空"，换 ±8 再来。

用法::

    python tools\\dbg\\gallery_harvest3.py --rows 16 --out assets\\du\\events_a   # 小样
    python tools\\dbg\\gallery_harvest3.py --max-rows 200 --out assets\\du\\events_a
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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

LIST = (0.03, 0.13, 0.26, 0.72)
ART = (0.545, 0.17, 0.315, 0.60)
TITLE = (0.44, 0.845, 0.34, 0.055)
#: 理想位置：目标行落在列表区高度的这个比例处（上面留一点上下文）
AIM_Y = 0.30

_PUNCT = re.compile(r"[\s·・\-—–_（）()\[\]【】「」《》<>:：;；,，.。!！?？'\"“”]+")


def norm(s: str) -> str:
    return _PUNCT.sub("", (s or "").strip())


def safe(s: str) -> str:
    return (re.sub(r"[\\/:*?\"<>|\s]+", "_", s).strip("_") or "unnamed")[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description="图鉴采集 v3（OCR 投票 + 闭环滚动）")
    ap.add_argument("--out", default="assets/du/events_a")
    ap.add_argument("--rows", type=int, default=0, help="最多采多少行（0=到列表底）")
    ap.add_argument("--max-rows", type=int, default=200)
    ap.add_argument("--settle", type=float, default=1.2, help="点击后等待秒")
    ap.add_argument("--debug", action="store_true", help="打印每次 OCR 的行与坐标")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_compat.automation import _OcrEngine

    out_dir = PROJECT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)
    eng = _OcrEngine()

    def ensure_fg() -> None:
        import win32gui

        wins: list[int] = []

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

    def shot():
        ensure_fg()
        return cv2.cvtColor(np.asarray(ctl.get_screenshot()), cv2.COLOR_RGB2BGR)

    def region_of(bgr, r):
        h, w = bgr.shape[:2]
        x1, y1 = int(r[0] * w), int(r[1] * h)
        x2, y2 = int((r[0] + r[2]) * w), int((r[1] + r[3]) * h)
        return bgr[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]

    # ---------------- OCR 投票 ----------------
    def rows_of(bgr, crop=LIST) -> list[dict]:
        """列表区 OCR（3 变体投票），返回 [{name,y,cx}]（y 为**整屏 1080 空间**）。"""
        h, w = bgr.shape[:2]
        reg = region_of(bgr, crop)
        ox, oy = int(crop[0] * w), int(crop[1] * h)
        variants = [("raw", reg, 1.0)]
        variants.append(("x2", cv2.resize(reg, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), 2.0))
        gray = cv2.cvtColor(reg, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        cb = cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR)
        variants.append(("clahe_x2", cv2.resize(cb, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), 2.0))

        cand: list[tuple[float, str, float, float]] = []   # (y_screen, text, score, cx_screen)
        for _name, img, scale in variants:
            try:
                res = eng.recognize(img)
            except Exception:                # noqa: BLE001
                continue
            for box, (text, score) in (res or []):
                t = (text or "").strip()
                if len(t) < 2:
                    continue
                # 表头「事件[101/128]」的括号常被 OCR 吃掉（变成 事件11017128），
                # 所以除了正则，再加两条：含 ≥4 位连续数字、或位置紧贴列表顶部。
                if re.search(r"\[\s*\d+\s*[/|1]\s*\d+\s*\]", t):
                    continue
                if re.search(r"\d{4,}", t):
                    continue
                if re.search(r"事件", t) and re.search(r"\d", t):
                    continue
                if re.search(r"\d+\s*天\s*\d+\s*小时", t):
                    continue
                ys = [p[1] / scale + oy for p in box]
                if (sum(ys) / len(ys)) < (LIST[1] * 1080 + 55):
                    continue                         # 列表区最上面那行是表头
                xs = [p[0] / scale + ox for p in box]
                cand.append((sum(ys) / len(ys), t, float(score), sum(xs) / len(xs)))
        # 按 y 聚类（同一行取高分文本）
        cand.sort()
        merged: list[dict] = []
        for y, t, sc, cx in cand:
            if merged and abs(merged[-1]["y"] - y) <= 22:
                if sc > merged[-1]["score"]:
                    merged[-1].update({"name": t, "score": sc, "cx": cx})
                continue
            merged.append({"name": t, "y": y, "score": sc, "cx": cx})
        return merged

    def title_of(bgr) -> str:
        auto._set_screenshot_for_test(bgr, pos=(0, 0))
        try:
            return (auto.get_single_line_text(crop=TITLE, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    def art_of(bgr):
        h, w = bgr.shape[:2]
        return bgr[int(ART[1] * h):int((ART[1] + ART[3]) * h),
                   int(ART[0] * w):int((ART[0] + ART[2]) * w)]

    def sig_of(art) -> str:
        g = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (16, 16), interpolation=cv2.INTER_AREA)
        return hashlib.md5(g.tobytes()).hexdigest()[:12]

    # ---------------- 闭环滚动 ----------------
    def list_box() -> tuple[int, int, int, int]:
        return (int((LIST[0] + LIST[2] * 0.5) * 1920), int(LIST[1] * 1080),
                int((LIST[0] + LIST[2] * 0.5) * 1920), int((LIST[1] + LIST[3]) * 1080))

    # ---------------- 光标位置（闭环基石，作者 2026-11-27 16:5x 建议） ----------------
    def win_rect() -> tuple[int, int, int, int]:
        """游戏窗口的屏幕矩形（物理像素）。"""
        import win32gui

        wins: list[int] = []

        def _cb(h, _):
            try:
                if win32gui.IsWindowVisible(h) and "星穹铁道" in win32gui.GetWindowText(h):
                    wins.append(h)
            except Exception:                # noqa: BLE001
                pass

        win32gui.EnumWindows(_cb, None)
        if not wins:
            return (0, 0, 1920, 1080)
        return win32gui.GetWindowRect(wins[0])

    def cursor_frac() -> tuple[float, float] | None:
        """当前光标位置，换算成**窗口内 0~1 比例**（与 drag_mouse 同一坐标系）。"""
        import ctypes
        from ctypes import wintypes

        left, top, right, bottom = win_rect()
        w, h = max(1, right - left), max(1, bottom - top)
        pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return None
        return ((pt.x - left) / w, (pt.y - top) / h)

    def drag_by(dy_pixels: float) -> None:
        """拖动列表内容 dy 像素（dy>0 向下滚 / dy<0 向上滚），**全程按光标闭环**。

        做法（作者建议）：读光标 → 夹到列表内部 → 分成不超过可见高度 45% 的小步 →
        每步都用光标实测位置作为起点 → 拖完再读光标确认真的移动了。
        这样**不可能溢出**，也不依赖"上一次拖到哪儿"的假设。
        """
        import win32gui

        left, top, right, bottom = win_rect()
        _w, _h = max(1, right - left), max(1, bottom - top)
        cx0, ytop0, _, ybot0 = list_box()
        lx = max(0.0, min(1.0, cx0 / 1920.0))
        ly_top = max(0.02, min(0.98, ytop0 / 1080.0))
        ly_bot = max(0.02, min(0.98, ybot0 / 1080.0))
        if ly_bot - ly_top < 0.10:
            return
        total = float(dy_pixels)
        steps = max(1, int(abs(total) / max(1.0, (ly_bot - ly_top) * 1080 * 0.45)) + 1)
        step = total / steps
        for _ in range(steps):
            ensure_fg()
            cur = cursor_frac()
            if cur is None:
                return
            fx, fy = cur
            # 光标必须在列表列内、且离边缘留出余量；否则先挪进去
            if not (0.04 <= fx <= 0.30) or not (ly_top + 0.03 <= fy <= ly_bot - 0.03):
                fy = min(max(fy, ly_top + 0.25), ly_bot - 0.25)
                auto.mouse_move(int(lx * 1920), int(fy * 1080))
                time.sleep(0.15)
                cur = cursor_frac() or (lx, fy)
                fx, fy = cur
            # 目标点：内容下移 = 光标往下拖
            ty = fy + step / 1080.0
            ty = max(ly_top + 0.02, min(ly_bot - 0.02, ty))
            if abs(ty - fy) < 0.004:
                return
            auto.drag_mouse((max(0.0, min(1.0, fx)), max(0.0, min(1.0, fy))),
                            (max(0.0, min(1.0, fx)), max(0.0, min(1.0, ty))),
                            duration=0.6)
            time.sleep(0.45)
            got = cursor_frac()
            if got is not None:
                moved = (got[1] - fy) * 1080
                want = (ty - fy) * 1080
                if abs(moved - want) > max(25.0, abs(want) * 0.4):
                    # 拖动没按预期执行：把光标复位再试一次同样的步
                    auto.mouse_move(int(lx * 1920), int(((ly_top + ly_bot) / 2) * 1080))
                    time.sleep(0.15)
        time.sleep(0.35)

    def scroll_to(row_name: str, tries: int = 4) -> dict | None:
        """闭环：把指定行拖到 AIM_Y 处（按 OCR 实测 y 计算像素差，拖完再校验）。"""
        want = norm(row_name)
        y_aim = (LIST[1] + LIST[3] * AIM_Y) * 1080
        for i in range(tries):
            rows = rows_of(shot())
            hit = next((r for r in rows if norm(r["name"])[:4] and
                        (norm(r["name"])[:4] in want or want[:4] in norm(r["name"]))), None)
            if hit is None:
                # 目标不在屏内 ⇒ 往下滚一屏的量
                before = [r["name"] for r in rows]
                drag_by(int((LIST[3] * 1080) * 0.6))
                after = [r["name"] for r in rows_of(shot())]
                if args.debug:
                    print(f"      滚动找目标：{len(before)}→{len(after)} 行")
                continue
            err = hit["y"] - y_aim
            if abs(err) <= 40:
                return hit
            drag_by(err)
        rows = rows_of(shot())
        return next((r for r in rows if norm(r["name"])[:4] and
                     (norm(r["name"])[:4] in want or want[:4] in norm(r["name"]))), None)

    index: list[dict] = []
    seen: set[str] = set()
    gaps: list[str] = []
    try:
        print("  先到列表顶部…")
        for _ in range(25):
            before = rows_of(shot())
            drag_by(-int((LIST[3] * 1080) * 0.8))        # 向上滚（负值）
            after = rows_of(shot())
            if before and after and set(norm(r["name"]) for r in before) == set(norm(r["name"]) for r in after):
                break
        print("  已在顶部")

        while len(index) < (args.rows or args.max_rows):
            rows = rows_of(shot())
            if not rows:
                print("  ✗ OCR 不到行 ⇒ 停止")
                break
            todo = [r for r in rows if norm(r["name"]) not in seen]
            if not todo:
                # 本屏都采过了 ⇒ 往下滚
                before = set(norm(r["name"]) for r in rows)
                drag_by(int((LIST[3] * 1080) * 0.5))
                after = set(norm(r["name"]) for r in rows_of(shot()))
                if not (before & after):
                    gaps.append("上一屏与本屏无重叠")
                    print("  ✗ 无重叠 ⇒ 停止（宁可少采）")
                    break
                if before == after:
                    print("  ✓ 滚动后不变 ⇒ 到底")
                    break
                continue

            r = todo[0]
            target = scroll_to(r["name"])
            if target is None:
                print(f"  ✗ 定位不到目标行 {r['name']!r} ⇒ 跳过并记录")
                gaps.append(r["name"])
                seen.add(norm(r["name"]))
                continue
            auto.click_element_with_pos(((target["cx"] - 40, target["y"] - 10),
                                         (target["cx"] + 40, target["y"] + 10)))
            time.sleep(args.settle)
            bgr = shot()
            art = art_of(bgr)
            if art.size == 0:
                continue
            ttl = title_of(bgr)
            if ttl and not (norm(ttl)[:3] and (norm(ttl)[:3] in norm(r["name"])
                                               or norm(r["name"])[:3] in norm(ttl))):
                print(f"    ⚠ 点了但标题是 {ttl!r}（目标 {r['name']!r}）⇒ 换 +8 再试一次")
                auto.click_element_with_pos(((target["cx"] - 40, target["y"] - 2),
                                             (target["cx"] + 40, target["y"] + 18)))
                time.sleep(args.settle)
                bgr = shot()
                art = art_of(bgr)
                ttl = title_of(bgr)
            name = ttl or r["name"]
            ok, buf = cv2.imencode(".png", art)
            if not ok:
                continue
            fname = f"{safe(name)}.png"
            (out_dir / fname).write_bytes(buf.tobytes())
            index.append({"file": fname, "row": r["name"], "title": ttl,
                          "sig": sig_of(art), "y_at_click": round(target["y"], 1)})
            seen.add(norm(r["name"]))
            if args.debug:
                print(f"    ✓ {name!r}（行名 {r['name']!r}，y={target['y']:.0f}）")
            else:
                print(f"    ✓ {name!r}")
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("harvest3 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        sigs = {x["sig"] for x in index}
        names = {norm(x["title"] or x["row"]) for x in index}
        (out_dir / "index.json").write_text(json.dumps(
            {"saved": len(index), "unique_names": len(names), "unique_sigs": len(sigs),
             "gaps": gaps, "items": index}, ensure_ascii=False, indent=2), encoding="utf-8")

    sigs = {x["sig"] for x in index}
    names = {norm(x["title"] or x["row"]) for x in index}
    print("\n  ---- 汇总 ----")
    print(f"  存图 {len(index)}   唯一名字 {len(names)}   唯一画面签名 {len(sigs)}")
    if gaps:
        print(f"  定位失败/空档：{gaps[:8]}")
    print(f"  输出：{out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
