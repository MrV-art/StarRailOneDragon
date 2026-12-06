"""一条龙启动前：若当前在「差分宇宙」里，先 **暂离** 回大世界（不结算）。

作者 2026-12-07 要求：上线时人停在差分宇宙里，一条龙要能自己退出去做日常。
设计见 `docs/状态机.md` §3.4 的 EXIT 表（这里只实现那 3 行）：

    in_run   （(n/13) / 位面-）      → ESC          → pause
    pause    （差分宇宙·周期演算 / 暂离）→ 点「暂离」 → world
    du_home  （狸狸通信/展开/开始游戏/拟合等级） → ESC → world

**绝不点「结束并结算」**（会把整局结算掉）。检测到也不点，直接报错退出。
"""

from __future__ import annotations

import re
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                                   # noqa: BLE001
        pass

_IN_RUN = re.compile(r"\(\s*\d+\s*/\s*13\s*\)")
_LOBBY_HINTS = ("狸狸通信", "拟合等级", "开始游戏")
_FORBIDDEN = ("结束并结算",)


def _log(msg: str) -> None:
    print(f"  [du_leave] {msg}", flush=True)


def _ocr(ctx) -> dict:
    img = ctx.controller.get_screenshot()
    if img is None:
        return {}
    try:
        return ctx.ocr.run_ocr(img) or {}
    except Exception as exc:                             # noqa: BLE001
        _log(f"OCR 失败：{type(exc).__name__}: {exc}")
        return {}


def _joined(res: dict) -> str:
    return "|".join(res.keys())


def in_run(texts: str) -> bool:
    return bool(_IN_RUN.search(texts)) or "位面-" in texts


def in_lobby(texts: str) -> bool:
    return any(k in texts for k in _LOBBY_HINTS)


def in_pause(texts: str) -> bool:
    return "差分宇宙·周期演算" in texts or ("暂离" in texts and "结束并结算" in texts)


def _esc(ctx) -> bool:
    for name in ("esc", "escape"):
        try:
            ctx.controller.btn_tap(name)
            return True
        except Exception:                                # noqa: BLE001
            continue
    _log("发 ESC 失败（两种键名都不认）")
    return False


def _click_text(ctx, res: dict, name: str) -> bool:
    hit = None
    for text, mr in res.items():
        if text.strip() == name:
            hit = mr
            break
    if hit is None:
        return False
    try:
        # 框架里 MatchResultList 用 .max.center（单个 rect 才有 .center）
        rect = getattr(hit, "max", hit)
        ctx.controller.click(rect.center)
        return True
    except Exception as exc:                             # noqa: BLE001
        _log(f"点「{name}」异常：{type(exc).__name__}: {exc}")
        return False


def leave_if_in_div_uni(ctx, max_steps: int = 10) -> bool:
    """在差分宇宙里就暂离回大世界；不在就立刻返回 True（不产生任何输入）。"""
    for step in range(1, max_steps + 1):
        res = _ocr(ctx)
        texts = _joined(res)
        if not texts:
            time.sleep(1.0)
            continue

        if any(k in texts for k in _FORBIDDEN) and in_pause(texts):
            # 暂停面板：只许点「暂离」，绝不点「结束并结算」
            if _click_text(ctx, res, "暂离"):
                _log(f"第{step}步：暂停面板 → 点「暂离」")
                time.sleep(1.8)
                continue
            _log(f"第{step}步：暂停面板可见但没找到「暂离」→ 不动")
            time.sleep(1.2)
            continue

        if in_run(texts):
            _log(f"第{step}步：在局内 → ESC")
            _esc(ctx)
            time.sleep(1.6)
            continue

        if in_lobby(texts):
            _log(f"第{step}步：在差分宇宙大厅 → ESC")
            _esc(ctx)
            time.sleep(1.6)
            continue

        _log(f"第{step}步：已不在差分宇宙（{'|'.join(list(res)[:4])}）→ 结束")
        return True

    _log(f"{max_steps} 步内没能退出差分宇宙")
    return False


def main() -> int:
    # 自测入口：需要 ctx
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "src"))
    from sr_od.context.sr_context import SrContext

    ctx = SrContext()
    ctx.init_by_config()
    ctx.init_ocr()
    ok = leave_if_in_div_uni(ctx)
    print(f"  [du_leave] 结果={ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
