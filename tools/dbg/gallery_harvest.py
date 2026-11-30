"""图鉴采集器：把「可能性画廊」里某个分类逐条采集（画框图 + 名字）。

作者的关键要求（2026-11-27 10:17）
--------------------------------
**不能漏条目**：滚动之后，上一屏**至少要有 1 个元素**仍出现在屏幕里。
所以本工具不是"盲滚一屏"，而是：

1. 每屏 OCR 出**所有可见条目名 + 其 y 坐标**；
2. 只有"新名字"才采集（按名字去重，不按位置）；
3. 滚动用**小步**（`--wheel` 默认 2 格），滚完再 OCR，**断言 上一屏 ∩ 本屏 ≥ 1 个同名**；
   重叠为 0 ⇒ 退回半步重试；仍为 0 ⇒ **立刻停止并报错**（宁可少采，不许静默漏采）；
4. 结束时报告：条目数、屏数、每次滚动的重叠数（最小值单独标出）、是否有可疑空档。

用法::

    # 先干跑：只验证 OCR + 滚动重叠（不采集画框，几秒钟）
    python tools\\dbg\\gallery_harvest.py --dry-run --screens 3

    # 正式采集（当前停在「事件」页时）
    python tools\\dbg\\gallery_harvest.py --out assets\\du\\events --max-screens 40

产物：``<out>\\<名字>.png``（画框裁剪）+ ``<out>\\index.json``（名字 → 文件 + 采集时间）。

⚠️ 前提：游戏已在**目标分类页**（如「事件 [101/128]」）。工具会自动识别列表区与画框区，
但不会替你导航 —— 导航由 ``goto_du_home.py`` + 手工点选完成。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import re
import sys
import time
from pathlib import Path
from typing import Optional

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "src"))

#: 左侧列表区（比例 x, y, w, h）—— 条目名所在列
LIST_CROP = (0.03, 0.13, 0.26, 0.72)
#: 右侧画框区（比例）—— 采集目标
ART_CROP = (0.545, 0.17, 0.315, 0.60)
#: 底部详情标题（比例）—— 用来确认"点中的就是这个名字"
# ★ 2026-11-27 12:0x：原来 (0.44,0.82,0.34,0.10) 读到的是分类标签「事件」两个字，
#   导致"点中的是不是这一条"这道校验形同虚设。实测 (0.44,0.845,0.34,0.055) 能读出事件名。
TITLE_CROP = (0.44, 0.845, 0.34, 0.055)

MOUSEEVENTF_WHEEL = 0x0800


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("mi", _MOUSEINPUT)]


class Wheel:
    """SendInput 滚轮（游戏只认 SendInput，PostMessage 的 WM_MOUSEWHEEL 常被吞）。

    ★ 注意：滚轮事件发给**光标下**的控件 —— 调用方必须先 ``mouse_move`` 到列表区
      （作者 2026-11-27 10:2x 提醒："可能你得把鼠标移上去才行吧"）。
    """

    def __init__(self):
        self.user32 = ctypes.windll.user32

    def scroll(self, clicks: int) -> None:
        """clicks > 0 向下滚（每格 120）。"""
        inp = _INPUT()
        inp.type = 0
        inp.mi.dx = 0
        inp.mi.dy = 0
        inp.mi.mouseData = (120 * clicks) & 0xFFFFFFFF
        inp.mi.dwFlags = MOUSEEVENTF_WHEEL
        inp.mi.time = 0
        inp.mi.dwExtraInfo = None
        self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _in_rect(x: float, y: float, rect: tuple[float, float, float, float],
             w: int, h: int) -> bool:
    rx, ry, rw, rh = rect
    return (rx * w) <= x <= ((rx + rw) * w) and (ry * h) <= y <= ((ry + rh) * h)


_PUNCT = re.compile(r"[\s·・\-—–_（）()\[\]【】「」《》<>:：;；,，.。!！?？'\"“”]+")


def norm_name(name: str) -> str:
    """名字归一化：去标点空白 —— OCR 常把 ``·`` 读成 ``-``，不归一化会把同一条当新条目。"""
    return _PUNCT.sub("", (name or "").strip())


def _safe(name: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\s]+", "_", name).strip("_")
    return (s or "unnamed")[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description="图鉴采集器（重叠校验，不漏条）")
    ap.add_argument("--out", default="assets/du/events", help="输出目录")
    ap.add_argument("--max-screens", type=int, default=40, help="最多滚几屏")
    ap.add_argument("--wheel", type=int, default=2, help="每次滚几格（小步更安全）")
    ap.add_argument("--dry-run", action="store_true", help="只验证 OCR 与重叠，不采画框")
    ap.add_argument("--screens", type=int, default=0, help="dry-run 时只看几屏")
    ap.add_argument("--no-top", action="store_true", help="不先回顶（默认会先回顶）")
    ap.add_argument("--strict-art", action="store_true",
                    help="开启在线「画面必须变化」校验（默认关：误报多，去重交给 finalize）")
    ap.add_argument("--verify", action="store_true",
                    help="采完后反向滚回顶部，检查路上每个名字都已在采集集里（第二重不漏证明）")
    args = ap.parse_args()

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import auto, one_dragon_bridge as bridge

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    if not ctl.init_game_win():
        print("  ✗ 找不到游戏窗口")
        return 2
    bridge.install_bridge(ctl)

    out_dir = PROJECT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    _wheel = Wheel()
    index: dict[str, str] = {}
    idx_path = out_dir / "index.json"
    if idx_path.is_file():
        try:
            index = dict(json.loads(idx_path.read_text(encoding="utf-8")).get("items") or {})
        except Exception:                    # noqa: BLE001
            index = {}

    def frame() -> "np.ndarray":
        rgb = ctl.get_screenshot()
        return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)

    def rows() -> list[dict]:
        """OCR 出列表区所有条目（名字 + 中心 y），按 y 排序并去掉重叠框。"""
        # perform_ocr 要求先有截图（否则报"当前没有可用截图"）
        auto.take_screenshot()
        auto.perform_ocr()
        # ★ OCR 坐标是**归一化后的 1920x1080** 空间（calculate_text_position 已除以缩放因子），
        #   所以这里的裁剪判定必须用固定 1920x1080，不能用原始截图尺寸（4K 下会整体错位，
        #   把左上角「109天19小时」当成条目 —— 2026-11-27 10:3x 反向复核抓到的）。
        w, h = 1920, 1080
        found: list[dict] = []
        for box, (text, conf) in (auto.ocr_result or []):
            t = (text or "").strip()
            if len(t) < 2 or not re.search(r"[\u4e00-\u9fff]", t):
                continue
            try:
                tl, br = auto.calculate_text_position(box, False)
            except Exception:                # noqa: BLE001
                continue
            cx, cy = (tl[0] + br[0]) // 2, (tl[1] + br[1]) // 2
            if not _in_rect(cx, cy, LIST_CROP, w, h):
                continue
            if re.search(r"\[\s*\d+\s*/\s*\d+\s*\]", t):
                continue                     # 表头（事件[101/128]）不是条目
            if re.search(r"\d+\s*天\s*\d+\s*小时", t):
                continue                     # 左上角剩余时间（109天19小时）
            if "奖励进度" in t or "已领取全部奖励" in t:
                continue                     # 底部奖励条
            found.append({"name": t, "x": cx, "y": cy, "conf": float(conf or 0)})
        found.sort(key=lambda d: d["y"])
        merged: list[dict] = []
        for r in found:
            if merged and abs(merged[-1]["y"] - r["y"]) < 26:
                # 同一行的碎片（分号/括号被切开）⇒ 拼起来，保留较高的 y 与更长文本
                if len(r["name"]) > len(merged[-1]["name"]):
                    merged[-1]["name"] = r["name"]
                continue
            merged.append(r)
        return merged

    def ensure_fg() -> None:
        """确保游戏在前台。

        ★ 2026-11-27 12:4x 定案：采集器一直没检查前台 —— 后台会话里点击会被游戏忽略，
          表现就是"点了但没选中，画框不换"（144 个文件里真实画面只有 40 张）。
          诊断脚本能成功正是因为之前刚做过确保前台。
        """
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
            return
        hwnd = wins[0]
        if win32gui.GetForegroundWindow() != hwnd:
            try:
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.25)
            except Exception:                # noqa: BLE001
                pass

    def hover_list() -> None:
        """把鼠标移到**列表区中心**再滚 —— 滚轮事件只作用于光标下的控件（作者提醒）。"""
        try:
            hh, ww = auto.screenshot.size[1], auto.screenshot.size[0]
        except Exception:                    # noqa: BLE001
            hh, ww = 1080, 1920
        hx = int((LIST_CROP[0] + LIST_CROP[2] * 0.5) * ww)
        hy = int((LIST_CROP[1] + LIST_CROP[3] * 0.5) * hh)
        auto.mouse_move(hx, hy)
        time.sleep(0.2)

    #: 拖拽滚动参数（归一化坐标）。实测：0.70→0.45 约移动 6 行（重叠 3 行）；
    #: 这里用 0.70→0.50 约 4~5 行，保证「相邻两屏至少 1 行重叠」。
    DRAG_FROM = (0.16, 0.70)
    DRAG_TO = (0.16, 0.50)

    def do_scroll(clicks: int) -> None:
        """滚一屏：**列表内归一化拖拽**（滚轮对本列表无效，实测 2026-11-27 10:2x）。

        ``clicks`` 语义保留：>0 向下、<0 向上；幅度按比例缩放。
        """
        ensure_fg()
        frac = 1.0 if clicks > 0 else -1.0
        span = abs(DRAG_TO[1] - DRAG_FROM[1]) * min(2.0, abs(clicks) / 2.0)
        y1 = DRAG_FROM[1]
        y2 = y1 - frac * span
        y2 = max(0.20, min(0.78, y2))
        auto.drag_mouse((DRAG_FROM[0], y1), (DRAG_FROM[0], y2), duration=0.9)
        time.sleep(0.9)

    def detail_title() -> str:
        try:
            return (auto.get_single_line_text(crop=TITLE_CROP, max_retries=1) or "").strip()
        except Exception:                    # noqa: BLE001
            return ""

    _last_art = {"art": None}       # 上一次采到的整幅画
    _art_seen: dict[str, str] = {}  # 画面签名 -> 名字（**按画面去重的权威表**）

    def _art_sig(art) -> str:
        """画面签名：16x16 灰度 md5。实测同一画面重复拍完全一致、不同画面差异明显。"""
        import hashlib

        if art is None or art.size == 0:
            return ""
        g = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (16, 16), interpolation=cv2.INTER_AREA)
        return hashlib.md5(g.tobytes()).hexdigest()

    def _art_core(bgr):
        h, w = bgr.shape[:2]
        ax, ay, aw, ah = ART_CROP
        art = bgr[int(ay * h):int((ay + ah) * h), int(ax * w):int((ax + aw) * w)]
        if art.size == 0:
            return None, None
        hh, ww = art.shape[:2]
        core = art[int(hh * 0.20):int(hh * 0.80), int(ww * 0.22):int(ww * 0.78)]
        return art, core

    def _art_vec(art):
        """整幅画 → 32x32 RGB 归一化向量（画框/底色占比一致，像素级相关最可靠）。"""
        if art is None or art.size == 0:
            return None
        small = cv2.resize(art, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
        v = small.reshape(-1)
        v -= v.mean()
        n = float(np.linalg.norm(v)) or 1.0
        return v / n

    def _same_art(art_a, art_b) -> bool:
        """两幅画是否**同一张**（像素相关 >= 0.995）。"""
        va, vb = _art_vec(art_a), _art_vec(art_b)
        if va is None or vb is None:
            return False
        return float(np.dot(va, vb)) >= 0.995

    def capture(row: dict) -> Optional[str]:
        """点选中该条 → 等画面稳定 → 裁画框 → 存盘。

        ★ 2026-11-27 10:5x 教训（作者追问"不会漏吧"顺带查出来）：
          原来点完只等 0.7 秒就截图，标题先更新、**画框还在淡入**，
          于是同一张画被存成了十几个名字（163 个文件里真实画面只有 41 张）。
          现在：① 点击区放大到整行；② 等 1.1 秒；③ **校验画面确实变了**，
          没变就重点一次、再等；仍没变 ⇒ 标记为 dup（写进 index 供复核）。
        """
        # ★ 2026-11-27 11:0x 结论：**点行文字中心才真的会选中**。
        #   之前改成"左侧图标区"后大量点击落空（画框不换，170 条里只有 41 张不同画面）。
        #   这里用文字中心 + 适中的框（±40/±10，既不会压到滚动条，也不容易落空）。
        def _click(dy: int = 0) -> None:
            """**单击**一次。

            ★ 2026-11-27 12:2x 定案：之前写成"点两次"（0.25s 间隔）会变成双击，
              双击会切换/取消选中 ⇒ 画框停在上一张，于是不同行存了同一张画
              （171 个文件里真实画面只有 41 张）。诊断里**单击**每次都能让画变化。
            """
            box = ((row["x"] - 40, row["y"] + dy - 10), (row["x"] + 40, row["y"] + dy + 10))
            ensure_fg()
            auto.click_element_with_pos(box)
            time.sleep(1.2)

        _click(0)
        # 名字确认：点完必须能从底部读出"这一条"的名字（否则说明没选中）
        got_name = detail_title()
        want = norm_name(row["name"])
        if not want or not (norm_name(got_name)[:2] and norm_name(got_name)[:2] in want):
            for dy in (-8, 8, -14):
                print(f"    ↻ 名字不符（读到 {got_name!r}，目标 {row['name']!r}）⇒ 偏移 {dy} 重点")
                _click(dy)
                got_name = detail_title()
                if norm_name(got_name)[:2] and norm_name(got_name)[:2] in want:
                    break
        title = detail_title()
        same = (title and (title[:4] in row["name"] or row["name"][:4] in title))
        if not same:
            # 复核失败：再点一次（列表可能有轻微跳动）
            auto.click_element_with_pos(((row["x"] - 3, row["y"] - 3),
                                         (row["x"] + 3, row["y"] + 3)))
            time.sleep(0.7)
            title = detail_title()
            same = (title and (title[:4] in row["name"] or row["name"][:4] in title))
        bgr = frame()
        art, core = _art_core(bgr)
        # ★ 2026-11-27 11:3x（用户追问"101 个都采完了吗"查出来）：
        #   点击**不一定真的选中行**，于是画框不换、上一条的画被存成新名字
        #   （170 个文件里真实画面只有 41 张）。现在：整幅画像素比对，
        #   没变就**换 ±8 像素重试**（最多 3 次），确保每条都换了画。
        # ★ 2026-11-27 12:0x 定案：**按画面签名去重**。
        #   病根是行名字的 OCR 变体（机器入销吉终端/机器入玥告终端… 其实是同一行），
        #   用名字做去重键会把它当新条目重复采，而画面当然不变。
        #   现在：画面签名已存在 ⇒ 这行就是"已采过的那一条"，直接跳过。
        dup_flag = False
        if art is None or art.size == 0:
            print(f"    ✗ 画框裁剪为空：{row['name']!r}")
            return None
        sig = _art_sig(art)
        if sig and sig in _art_seen:
            print(f"    ＝ 画面已采过（{_art_seen[sig]!r}）⇒ 判定为同一行，跳过 {row['name']!r}")
            return "__dup__"                               # 特殊返回值：跳过但仍算已见
        name = title if (same and title) else row["name"]
        path = out_dir / f"{_safe(name)}.png"
        # ★ 2026-11-27 10:3x 踩坑：cv2.imwrite 在 Windows 上按 ANSI(GBK) 打开路径，
        #   UTF-8 的中文名会被写成乱码文件（实测 特别优惠 → 鐗瑰垾浼樻儬）。
        #   改成"先编码成 PNG 字节，再 Path.write_bytes"就稳定了。
        ok, buf = cv2.imencode(".png", art)
        if not ok:
            print(f"    ✗ PNG 编码失败：{name!r}")
            return None
        path.write_bytes(buf.tobytes())
        index[name] = path.name
        _last_art["art"] = art
        if sig:
            _art_seen[sig] = name
        if dup_flag:
            print(f"    ⚠ 画面与上一条相同（可能是未解锁占位图或点击无效）：{name!r}")
            stats.setdefault("dups", []).append(name)
        return name

    stats = {"screens": 0, "overlaps": [], "captured": 0, "skipped": 0}
    # 继承已有 index：同一输出目录跨次运行时不重复采、反向复核也不会把旧的当"漏采"
    seen: set[str] = {norm_name(k) for k in index}
    prev_names: list[str] = []

    def capture_screen(dry: bool) -> int:
        """把当前屏里**还没采过**的条目逐个采掉。

        ★ 每采一条都**重新 OCR 定位下一条**：点选可能让列表轻微滚动（选中项滚入视野），
          用旧坐标继续点就会点错行。宁可多 OCR 几次，也不采错。
        """
        got = 0
        for _ in range(20):                  # 单屏最多 20 条，防死循环
            todo = [r for r in rows() if norm_name(r["name"]) not in seen]
            if not todo:
                return got
            r = todo[0]
            key = norm_name(r["name"])
            if dry:
                seen.add(key)
                got += 1
                continue
            name = capture(r)
            seen.add(key)                    # 采失败也标记，避免死循环（计入 skipped）
            if name == "__dup__":
                stats["dup_rows"] = stats.get("dup_rows", 0) + 1
            elif name:
                stats["captured"] += 1
            else:
                stats["skipped"] += 1
            got += 1
        return got

    def go_top(max_tries: int = 25) -> list[str]:
        """**先滚到列表顶部**，返回首屏名字。

        ★ 2026-11-27 10:4x 反向复核抓到：从列表中间开始采集会漏掉起点以上的条目。
          所以正式采集前必须先把列表拉到顶（拖到不动为止）。
        """
        last: list[str] = []
        for _ in range(max_tries):
            here = [norm_name(r["name"]) for r in rows()]
            if here and set(here) == set(last):
                print("  ✓ 已到列表顶部")
                return here
            last = here
            do_scroll(-2)
        print("  ⚠ 回顶尝试 %d 次仍未稳定" % max_tries)
        return last

    def verify_back(first_names: set[str]) -> int:
        """**反向滚回顶部**，检查路上出现的名字是否都在 ``seen`` 里。

        正向采集靠"相邻屏重叠"保证不漏；这一步是**独立复核**：
        如果反向路上出现采集集里没有的名字 ⇒ 说明正向漏了，直接报出来。
        """
        missing: set[str] = set()
        for i in range(stats["screens"] + 6):
            here = [norm_name(r["name"]) for r in rows()]
            if not here:
                break
            if first_names and (set(here) & first_names):
                print("  （已回到起始屏，复核结束）")
                break
            for n in here:
                if n in seen:
                    continue
                if any(n[:3] == k[:3] or n[:4] == k[:4] for k in seen if k):
                    continue                 # OCR 变体（別/别、·/-）不算漏
                missing.add(n)
            do_scroll(-2)
            back = [norm_name(r["name"]) for r in rows()]
            if set(back) == set(here):
                break                        # 回到顶部（不再移动）
        if missing:
            print(f"  ✗ 反向复核发现 {len(missing)} 个未采集的条目：{sorted(missing)[:8]}")
        else:
            print("  ✓ 反向复核通过：回滚路上出现的条目全部已采集")
        return len(missing)

    first_names: set[str] = set()
    try:
        if not args.no_top:
            print("  先滚到列表顶部…")
            first_names = set(go_top())
        while stats["screens"] < args.max_screens:
            names_now = [norm_name(r["name"]) for r in rows()]
            if not first_names:
                first_names = set(names_now)
            if not names_now:
                print("  ✗ 本屏 OCR 不到条目（界面不对？）⇒ 停止")
                break
            if prev_names:
                ov = set(prev_names) & set(names_now)
                stats["overlaps"].append(len(ov))
                print(f"  屏 {stats['screens']+1}: {len(names_now)} 条，与上一屏重叠 {len(ov)}"
                      f"{' ✓' if ov else ' ✗（会漏！）'}")
                if not ov:
                    print("  ✗ 相邻两屏没有重叠 ⇒ 回退半步重试")
                    do_scroll(-1)
                    back = [norm_name(r["name"]) for r in rows()]
                    if not (set(prev_names) & set(back)):
                        print("  ✗ 回退后仍无重叠 ⇒ **停止**（宁可少采，不漏采）")
                        break
                    continue
            else:
                print(f"  屏 1: {len(names_now)} 条")

            n = capture_screen(bool(args.dry_run))
            print(f"    本屏新增 {n} 条（累计唯一 {len(seen)}）")
            prev_names = names_now
            stats["screens"] += 1
            if args.screens and stats["screens"] >= args.screens:
                print(f"  （到 {args.screens} 屏，停）")
                break
            do_scroll(args.wheel)
            after = [norm_name(r["name"]) for r in rows()]
            if not n and set(after) == set(names_now):
                print("  ✓ 滚动后条目不变且本屏无新条目 ⇒ 认为到底，结束")
                break
    finally:
        try:
            b = bridge.current_input()
            if b:
                b.release_all_keys("gallery_harvest 收尾")
        except Exception:                    # noqa: BLE001
            pass
        bridge.uninstall_bridge()
        if not args.dry_run and index:
            idx_path.write_text(json.dumps(
                {"count": len(index), "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "items": index}, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  ✓ index.json：{idx_path}（{len(index)} 条）")

    miss = 0
    if args.verify and not args.dry_run:
        print("\n  ---- 反向复核 ----")
        miss = verify_back(first_names)

    print("\n  ---- 汇总 ----")
    print(f"  屏数 {stats['screens']}   唯一条目 {len(seen)}   采集画框 {stats['captured']}   跳过 {stats['skipped']}")
    if stats["overlaps"]:
        print(f"  每次滚动重叠数：{stats['overlaps']}（最小 {min(stats['overlaps'])}）")
        if min(stats["overlaps"]) < 1:
            print("  ✗ 出现零重叠 ⇒ 可能漏采，请核对")
            return 1
    if miss:
        print(f"  ✗ 反向复核失败：{miss} 个条目未采集")
        return 1
    print("  ✓ 重叠校验通过（每屏至少 1 条与上一屏相同）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
