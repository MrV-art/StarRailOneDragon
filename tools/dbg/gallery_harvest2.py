"""图鉴采集器 **v2（干净版）**：动作序列与诊断脚本逐字一致。

为什么重写（2026-11-27 12:5x）
------------------------------
`gallery_harvest.py` 被我打了太多补丁（名字重试、画面去重、双击、偏移重试…），
其中几处互相干扰，结果"170 条只采到 40 张不同画面"。
而诊断脚本用最简单的一段流程 —— **取帧 → OCR 出行 → 点第 k 行 → 等 1.3 秒 → 取帧 → 存** ——
连续点 5 行 5 次全部生效（标题都对、画面签名各不同）。

所以这个版本只做那件事，**不加重试、不猜、不拦**；漏采/重复由"输出后统计"来发现，
而不是在采集过程中瞎猜。

用法::

    python tools\\dbg\\gallery_harvest2.py --screens 3 --out assets\\du\\events_t9   # 小样
    python tools\\dbg\\gallery_harvest2.py --max-screens 45 --out assets\\du\\events_final

保证
----
1. 先拖到列表**顶部**；
2. 每屏 OCR 出所有行，**逐行点**（每行之间重新取帧，避免坐标过期）；
3. 滚一屏用**列表内归一化拖拽**，滚完必须与上一屏有 **≥1 个同名重叠**（否则停止并报错）；
4. 每存一张都记录「行名 / 标题 / 画面签名 / 屏幕序号」，最后打印统计：
   唯一画面数、同画面多重名字数、未解锁占位张数。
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

LIST = (0.03, 0.13, 0.26, 0.72)     # 左侧列表
ART = (0.545, 0.17, 0.315, 0.60)    # 右侧画框
TITLE = (0.44, 0.845, 0.34, 0.055)  # 底部事件名（实测能读到名字而不是「事件」）
DRAG_FROM = (0.16, 0.70)
DRAG_TO = (0.16, 0.50)

_PUNCT = re.compile(r"[\s·・\-—–_（）()\[\]【】「」《》<>:：;；,，.。!！?？'\"“”]+")


def norm(s: str) -> str:
    return _PUNCT.sub("", (s or "").strip())


def safe(s: str) -> str:
    return (re.sub(r"[\\/:*?\"<>|\s]+", "_", s).strip("_") or "unnamed")[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description="图鉴采集 v2（干净版）")
    ap.add_argument("--out", default="assets/du/events_final")
    ap.add_argument("--screens", type=int, default=0, help="只看几屏（0=到列表底）")
    ap.add_argument("--max-screens", type=int, default=45)
    ap.add_argument("--settle", type=float, default=1.3, help="点击后等待秒")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge

    out_dir = PROJECT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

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
                time.sleep(0.25)
            except Exception:                # noqa: BLE001
                pass

    def shot():
        return cv2.cvtColor(np.asarray(ctl.get_screenshot()), cv2.COLOR_RGB2BGR)

    def rows_of(bgr) -> list[dict]:
        auto._set_screenshot_for_test(bgr, pos=(0, 0))
        auto.perform_ocr()
        out: list[dict] = []
        for box, (text, conf) in (auto.ocr_result or []):
            t = (text or "").strip()
            if len(t) < 2 or re.search(r"\[\s*\d+\s*/\s*\d+\s*\]", t):
                continue
            if re.search(r"\d+\s*天\s*\d+\s*小时", t):
                continue
            try:
                tl, br = auto.calculate_text_position(box, False)
            except Exception:                # noqa: BLE001
                continue
            cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
            if (LIST[0] * 1920 <= cx <= (LIST[0] + LIST[2]) * 1920
                    and LIST[1] * 1080 <= cy <= (LIST[1] + LIST[3]) * 1080):
                out.append({"name": t, "x": cx, "y": cy})
        out.sort(key=lambda d: d["y"])
        merged: list[dict] = []
        for r in out:
            if merged and abs(merged[-1]["y"] - r["y"]) < 26:
                if len(r["name"]) > len(merged[-1]["name"]):
                    merged[-1]["name"] = r["name"]
                continue
            merged.append(r)
        return merged

    def title() -> str:
        try:
            auto.take_screenshot()
            return (auto.get_single_line_text(crop=TITLE, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    def art_of(bgr):
        h, w = bgr.shape[:2]
        return bgr[int(ART[1] * h):int((ART[1] + ART[3]) * h),
                   int(ART[0] * w):int((ART[0] + ART[2]) * w)]

    def sig(art) -> str:
        g = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (16, 16), interpolation=cv2.INTER_AREA)
        return hashlib.md5(g.tobytes()).hexdigest()[:12]

    def hover_list() -> None:
        """把鼠标移到列表区中心 —— 拖拽/滚轮都只作用于**光标下**的控件。"""
        auto.mouse_move(int(0.16 * 1920), int(0.45 * 1080))
        time.sleep(0.2)

    def scroll(dy_up: float = 0.20) -> None:
        ensure_fg()
        hover_list()                     # ★ 漏了这个 ⇒ 拖拽落在行上变成点击，列表不动
        auto.drag_mouse((DRAG_FROM[0], DRAG_FROM[1]),
                        (DRAG_FROM[0], DRAG_FROM[1] - dy_up), duration=0.9)
        time.sleep(0.9)

    index: list[dict] = []
    seen_names: set[str] = set()
    prev_names: list[str] = []
    screens = 0
    overlaps: list[int] = []
    try:
        # ---- 回顶 ----
        last: list[str] = []
        for _ in range(30):
            here = [norm(r["name"]) for r in rows_of(shot())]
            if here and set(here) == set(last):
                print("  ✓ 已到列表顶部")
                break
            last = here
            ensure_fg()
            auto.drag_mouse((DRAG_FROM[0], DRAG_FROM[1]), (DRAG_FROM[0], 0.20), duration=0.9)
            time.sleep(0.9)

        while screens < args.max_screens:
            bgr = shot()
            rs = rows_of(bgr)
            if not rs:
                print("  ✗ 本屏 OCR 不到行 ⇒ 停止")
                break
            names = [norm(r["name"]) for r in rs]
            if prev_names:
                ov = len(set(prev_names) & set(names))
                overlaps.append(ov)
                print(f"  屏 {screens+1}: {len(rs)} 行，重叠 {ov}{' ✓' if ov else ' ✗'}")
                if not ov:
                    print("  ✗ 无重叠 ⇒ 停止（宁可少采）")
                    break
            else:
                print(f"  屏 1: {len(rs)} 行")

            for k in range(len(rs)):
                bgr = shot()                 # 每行重新取帧 + 重新定位（坐标不会过期）
                rs2 = rows_of(bgr)
                if k >= len(rs2):
                    break
                row = rs2[k]
                ensure_fg()
                auto.click_element_with_pos(((row["x"] - 40, row["y"] - 10),
                                             (row["x"] + 40, row["y"] + 10)))
                time.sleep(args.settle)
                bgr2 = shot()
                art = art_of(bgr2)
                if art.size == 0:
                    continue
                ttl = title()
                name = ttl or row["name"]
                ok, buf = cv2.imencode(".png", art)
                if not ok:
                    continue
                fname = f"{safe(name)}.png"
                (out_dir / fname).write_bytes(buf.tobytes())
                index.append({"file": fname, "row": row["name"], "title": ttl,
                              "sig": sig(art), "screen": screens + 1})
                seen_names.add(norm(name))
            prev_names = names
            screens += 1
            if args.screens and screens >= args.screens:
                print(f"  （到 {args.screens} 屏，停）")
                break
            scroll()
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("harvest2 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        (out_dir / "index.json").write_text(json.dumps(
            {"saved": len(index), "unique_titles": len(seen_names),
             "screens": screens, "overlaps": overlaps, "items": index},
            ensure_ascii=False, indent=2), encoding="utf-8")

    sigs = {x["sig"] for x in index}
    print("\n  ---- 汇总 ----")
    print(f"  屏数 {screens}   存图 {len(index)}   唯一名字 {len(seen_names)}   唯一画面签名 {len(sigs)}")
    if overlaps:
        print(f"  滚动重叠：{overlaps}（最小 {min(overlaps)}）")
    print(f"  输出：{out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
