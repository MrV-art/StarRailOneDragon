"""M0 调试设施入口：``attach(controller)`` 一行把"录制回放"接进任何自动化脚本。

用法（自动化脚本最前面加两行）::

    import sys; sys.path.insert(0, r"<repo>\\tools")
    import dbg
    dbg.attach(ctl, name="divuni", fps=1.0)      # 之后所有截图都走 CaptureGate

    ...
    dbg.detach()                                  # 收尾：落盘 + 生成 replay.html

设计约束（见 docs/差分宇宙-调试方案-M0M1规格.md）：
* **单点截图**：attach 后 compat 的帧提供者改成 gate，其它人再也不会直接碰 controller；
* **零侵入**：没 attach 时 ``dbg.event`` 是 no-op；
* **不阻塞**：帧落盘在采样线程里，识别侧只等 gate 的锁，不等磁盘。
"""

from __future__ import annotations

import atexit
import shutil
import sys
import time
from pathlib import Path
from typing import Callable, Optional

# 本机控制台是 GBK(936)：日志里的 ✓/✗/⇒ 不设 errors=replace 会直接崩掉整次运行。
# 见 AGENTS.md「写命令与改文件的三条避坑纪律」最后一条。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

from .gate import CaptureGate
from .session import SessionRecorder

_PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = _PROJECT / "debug" / "sessions"

_session: Optional[SessionRecorder] = None
_gate: Optional[CaptureGate] = None
_prev_provider = None
_attached = False


# ---- 读取项目源码（compat 在 src 下） --------------------------------------
def _ensure_src_on_path() -> None:
    import sys

    src = str(_PROJECT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)


def _compat():
    _ensure_src_on_path()
    from sr_od.app.div_uni.m7a_compat import dbg as compat_dbg
    from sr_od.app.div_uni.m7a_compat.one_dragon_bridge import make_frame_provider
    from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot

    return compat_dbg, make_frame_provider, Screenshot


def _real_resolution(controller) -> Optional[list[int]]:
    """尽量拿到游戏窗口**真实**分辨率（诊断用；拿不到就 None）。"""
    try:
        win = getattr(controller, "game_win", None)
        if win is not None and hasattr(win, "win_rect"):
            rect = win.win_rect
            return [int(rect.width), int(rect.height)]
    except Exception:                        # noqa: BLE001
        pass
    return None


def attach(
    controller,
    *,
    root: Path | str | None = None,
    name: str = "",
    fps: float = 1.0,
    min_interval: float = 0.05,
    max_frames: int = 1200,
    ring_size: int = 20,
    note: str = "",
    meta_fn: Optional[Callable[[], dict]] = None,
) -> SessionRecorder:
    """接入录制（幂等：重复调用返回同一个 session）。"""
    global _session, _gate, _prev_provider, _attached
    if _attached and _session is not None:
        return _session

    compat_dbg, make_frame_provider, Screenshot = _compat()
    root_dir = Path(root) if root else DEFAULT_ROOT
    root_dir.mkdir(parents=True, exist_ok=True)

    extra = {
        "note": note,
        "real_resolution": _real_resolution(controller),
        "git_commit": _git_commit(),
        "python": _python_version(),
    }
    sess = SessionRecorder(root_dir, name=name, fps=fps, max_frames=max_frames,
                           ring_size=ring_size, extra_meta=extra)
    gate = CaptureGate(controller, min_interval=min_interval)

    # 帧提供者切到 gate（compat 只用到 get_screenshot，所以把 gate 当伪控制器）
    try:
        _prev_provider = getattr(Screenshot, "_frame_provider", None)
    except Exception:                        # noqa: BLE001
        _prev_provider = None
    Screenshot.set_frame_provider(make_frame_provider(gate))

    # 事件总线 → session
    compat_dbg.set_sink(lambda kind, data: sess.event(kind, data))

    def _meta() -> dict:
        out: dict = {}
        try:
            if meta_fn:
                out.update(meta_fn() or {})
        except Exception:                    # noqa: BLE001
            pass
        return out

    sess.start_sampling(gate, meta_fn=_meta)
    _session, _gate, _attached = sess, gate, True
    atexit.register(detach)
    compat_dbg.event("note", text=f"session 开始：{sess.dir.name}", note=note)
    return sess


def detach(build: bool = True) -> Optional[dict]:
    """收尾：停采样、恢复帧提供者、生成 replay.html。返回统计。"""
    global _session, _gate, _prev_provider, _attached
    if not _attached or _session is None:
        return None
    compat_dbg, _mk, Screenshot = _compat()
    compat_dbg.set_sink(None)
    try:
        if _prev_provider is not None:
            Screenshot.set_frame_provider(_prev_provider)
        else:
            Screenshot.set_frame_provider(None)
    except Exception:                        # noqa: BLE001
        pass
    info = _session.close()
    info["gate"] = dict(_gate.summary()) if _gate else {}
    if build:
        try:
            from .replay import build_replay

            info["replay"] = str(build_replay(_session.dir))
        except Exception as exc:             # noqa: BLE001
            info["replay_error"] = f"{type(exc).__name__}: {exc}"
    _session, _gate, _attached = None, None, False
    return info


# ---- 便捷转发 -------------------------------------------------------------
def event(kind: str, **data) -> None:
    """转发到 compat 事件总线（未 attach 时 no-op）。"""
    try:
        compat_dbg, _mk, _sc = _compat()
        compat_dbg.event(kind, **data)
    except Exception:                        # noqa: BLE001
        pass


def snapshot(reason: str, **data) -> None:
    try:
        compat_dbg, _mk, _sc = _compat()
        compat_dbg.snapshot(reason, **data)
    except Exception:                        # noqa: BLE001
        pass


def current() -> Optional[SessionRecorder]:
    return _session


def gate() -> Optional[CaptureGate]:
    return _gate


# ---- 杂项 -----------------------------------------------------------------
def _git_commit() -> Optional[str]:
    try:
        import subprocess

        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(_PROJECT),
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except Exception:                        # noqa: BLE001
        return None


def _python_version() -> str:
    import sys

    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def prune(root: Path | str | None = None, keep: int = 10) -> list[str]:
    """只保留最近 ``keep`` 个 session（手动调用；自动化不会自动删）。"""
    root_dir = Path(root) if root else DEFAULT_ROOT
    if not root_dir.is_dir():
        return []
    dirs = sorted([p for p in root_dir.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    removed = []
    for p in dirs[keep:]:
        try:
            shutil.rmtree(p)
            removed.append(p.name)
        except Exception:                    # noqa: BLE001
            pass
    return removed
