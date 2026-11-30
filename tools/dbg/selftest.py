"""M0 离线自测：**不开游戏**，用假摄像头（PNG 目录 / 合成帧）跑通全链路。

覆盖 M0 验收（见 docs/差分宇宙-调试方案-M0M1规格.md §1.6）：
1. 单点截图：多线程并发高频取帧时，底层控制器调用次数 ≤ 取帧次数，且无异常；
2. session 落盘：帧库 + events.jsonl + meta.json 都有内容；
3. 回放页：``replay.html`` 生成且内联了帧与事件的 JSON；
4. attach/detach 全链路：compat 的帧提供者确实被切到 gate（``Screenshot.take_screenshot`` 可用）。

用法::

    python tools\\dbg\\selftest.py
    python tools\\dbg\\selftest.py --frames debug\\rec4k      # 指定真实历史帧
退出码 0 = 全部通过。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys

# 本机控制台 GBK：先设 errors=replace，避免 ✓/✗/⇒ 让整次运行崩掉
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "tools"))

import dbg  # noqa: E402  (需要先加 tools 到 sys.path)
from dbg.gate import CaptureGate  # noqa: E402
from dbg.replay import build_replay  # noqa: E402
from dbg.session import SessionRecorder  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [OK]   {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILS.append(msg)


# --------------------------------------------------------------------------
class FakeController:
    """假摄像头：按顺序循环输出帧，并统计真实调用次数。"""

    def __init__(self, frames: list[np.ndarray], delay: float = 0.002):
        self._frames = frames
        self._i = 0
        self._delay = delay
        self.calls = 0
        self._lock = threading.Lock()

    def get_screenshot(self) -> np.ndarray:
        with self._lock:
            self.calls += 1
            f = self._frames[self._i % len(self._frames)]
            self._i += 1
        if self._delay:
            time.sleep(self._delay)
        return f


def synthetic_frames(n: int = 8, w: int = 1920, h: int = 1080) -> list[np.ndarray]:
    """合成帧：带位置变化的方块 + 帧号，便于肉眼确认回放与 diff 有效。"""
    out = []
    for i in range(n):
        img = np.full((h, w, 3), 24, np.uint8)
        x = 120 + i * 180
        cv2.rectangle(img, (x, 400), (x + 260, 760), (200, 120, 40), -1)
        cv2.putText(img, f"frame {i}", (60, 120), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (240, 240, 240), 6)
        cv2.circle(img, (w - 300, 200 + i * 20), 60, (60, 200, 240), -1)
        out.append(img)
    return out


def load_frames(frames_dir: Path | None) -> list[np.ndarray]:
    if frames_dir and frames_dir.is_dir():
        shots = sorted(list(frames_dir.glob("*.png")) + list(frames_dir.glob("*.jpg")))
        out = []
        for p in shots[:40]:
            img = cv2.imread(str(p))
            if img is None:
                continue
            if img.shape[1] != 1920 or img.shape[0] != 1080:
                img = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
            out.append(img)
        if out:
            print(f"  使用历史帧 {len(out)} 张（{frames_dir}）")
            return out
    print("  没有可用历史帧 ⇒ 使用合成帧")
    return synthetic_frames()


# --------------------------------------------------------------------------
def test_gate_concurrency(frames: list[np.ndarray]) -> None:
    print("\n[1] CaptureGate 并发安全")
    fake = FakeController(frames, delay=0.001)
    gate = CaptureGate(fake, min_interval=0.0)
    results: list[int] = []
    errors: list[str] = []
    grabs_per_thread, threads = 120, 3

    def worker() -> None:
        try:
            for _ in range(grabs_per_thread):
                f = gate.grab()
                if f is not None:
                    results.append(f.shape[0])
        except Exception as exc:             # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")

    ts = [threading.Thread(target=worker) for _ in range(threads)]
    t0 = time.monotonic()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    spent = time.monotonic() - t0
    total = grabs_per_thread * threads
    print(f"   {threads} 线程 × {grabs_per_thread} 次取帧，用时 {spent:.2f}s；"
          f"控制器实际调用 {fake.calls} 次，gate 统计 {gate.summary()}")
    check(not errors, f"并发取帧无异常（{errors[:2]}）")
    check(len(results) == total, f"所有取帧都拿到帧（{len(results)}/{total}）")
    check(fake.calls <= total, "控制器调用次数 ≤ 取帧次数（没有并发重复截图）")
    check(len(set(results)) == 1, "所有帧尺寸一致")

    print("\n[2] 短缓存生效（min_interval）")
    fake2 = FakeController(frames)
    gate2 = CaptureGate(fake2, min_interval=0.05)
    for _ in range(50):
        gate2.grab()
    s = gate2.summary()
    print(f"   50 次密集取帧 ⇒ 实际抓帧 {fake2.calls} 次，缓存命中 {s['cached']} 次")
    check(fake2.calls < 50, "缓存窗口内复用上一帧（控制器没被反复调用）")


def test_session_and_replay(frames: list[np.ndarray], keep_dir: bool = False) -> Path | None:
    print("\n[3] SessionRecorder + 回放页")
    tmp_root = Path(tempfile.mkdtemp(prefix="dbg-selftest-"))
    fake = FakeController(frames, delay=0.001)
    gate = CaptureGate(fake, min_interval=0.0)
    sess = SessionRecorder(tmp_root, name="selftest", fps=8.0, max_frames=200, ring_size=10,
                           extra_meta={"note": "M0 离线自测"})
    sess.start_sampling(gate)
    for i in range(6):
        time.sleep(0.15)
        sess.event("state", {"name": f"step-{i}", "why": "selftest"})
        sess.event("action", {"key": "w", "phase": "down", "why": "自测按键"})
        sess.event("detect", {"name": "door", "ok": True,
                             "boxes": [[600 + i * 10, 300, 900 + i * 10, 620]],
                             "scores": [0.93]})
    sess.snapshot("自测事故快照")
    info = sess.close()
    print(f"   session: {info}")
    check(info["frames"] > 0, f"帧库有帧（{info['frames']}）")
    check(info["events"] > 0, f"事件日志有内容（{info['events']}）")
    check((sess.dir / "meta.json").is_file(), "meta.json 存在")
    ev_lines = (sess.dir / "events.jsonl").read_text(encoding="utf-8").strip().splitlines()
    check(len(ev_lines) >= 10, f"events.jsonl 行数合理（{len(ev_lines)}）")
    kinds = {json.loads(x)["kind"] for x in ev_lines if x.strip()}
    check({"state", "action", "detect", "frame"} <= kinds, f"事件类型齐全：{sorted(kinds)}")

    html = build_replay(sess.dir)
    text = html.read_text(encoding="utf-8")
    print(f"   replay.html = {html}（{len(text) / 1024:.1f} KB）")
    check(html.is_file() and html.stat().st_size > 5000, "replay.html 生成且有内容")
    check("const FRAMES" in text and "const EVENTS" in text, "回放页内联了帧与事件数据")
    check("frames/000000.jpg" in text, "回放页引用了帧文件")
    check("<!DOCTYPE html>" in text and "http://" not in text and "https://" not in text,
          "回放页自包含（无外部请求）")

    if keep_dir:
        print(f"   （保留自测目录：{tmp_root}）")
    else:
        shutil.rmtree(tmp_root, ignore_errors=True)
        print("   （已清理临时目录）")
    return html if keep_dir else None


def test_attach_pipeline(frames: list[np.ndarray]) -> None:
    print("\n[4] attach/detach 全链路（compat 帧提供者 → gate）")
    tmp_root = Path(tempfile.mkdtemp(prefix="dbg-attach-"))
    fake = FakeController(frames)
    try:
        _sess = dbg.attach(fake, root=tmp_root, name="attach-selftest", fps=6.0,
                          note="M0 attach 自测")
        check(dbg.gate() is not None, "attach 后能拿到 gate")
        for i in range(5):
            dbg.event("state", name=f"attach-{i}")
            time.sleep(0.1)

        # 走 compat 的截图入口，验证帧确实经 gate 供给（不碰真游戏）
        src = str(PROJECT / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot

        shot = Screenshot.take_screenshot("崩坏：星穹铁道")
        check(bool(shot) and len(shot) == 3, f"compat 截图经 gate 可用（返回 {len(shot) if shot else 0} 项）")
        if shot:
            img, pos, scale = shot
            check(img is not None and img.size[0] > 0, f"帧有效 {img.size}，pos={pos[:2]}，scale={scale}")

        info = dbg.detach()
        check(bool(info) and info.get("frames", 0) > 0, f"detach 落盘成功 {info and info.get('frames')}")
        check(bool(info) and Path(str(info.get("replay"))).is_file(), "detach 自动生成 replay.html")
        gstats = (info or {}).get("gate", {})
        print(f"   gate 统计：{gstats}")
        check(fake.calls <= gstats.get("grabs", 10 ** 9), "经 gate 后控制器调用次数受控")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="M0 离线自测")
    ap.add_argument("--frames", default=str(PROJECT / "debug" / "rec4k"),
                    help="历史帧目录（默认 debug/rec4k；没有就用合成帧）")
    ap.add_argument("--keep", action="store_true", help="保留自测 session 目录便于打开回放")
    args = ap.parse_args()

    print("=" * 66)
    print("M0 离线自测（不需要游戏）")
    print("=" * 66)
    frames = load_frames(Path(args.frames) if args.frames else None)
    print(f"  帧源：{len(frames)} 张，尺寸 {frames[0].shape[1]}x{frames[0].shape[0]}")

    test_gate_concurrency(frames)
    test_session_and_replay(frames, keep_dir=args.keep)
    test_attach_pipeline(frames)

    print("\n" + "=" * 66)
    if FAILS:
        print(f"结果：FAIL（{len(FAILS)} 项）")
        for f in FAILS:
            print(f"  - {f}")
        return 1
    print("结果：PASS（M0 全链路离线可用）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
