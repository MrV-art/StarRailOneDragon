# -*- coding: utf-8 -*-
"""一条龙启动前：如果人停在差分宇宙里，先「暂离」回主世界。

为什么需要（2026-12-07 作者提的洞）
----------------------------------
上线时角色停在差分宇宙**局内**，一条龙以为自己在"大世界"，于是直接去按 F / 开指南，
结果一个日常都做不了，还把整局卡在那里。

实现：**表驱动**（唯一实现）
--------------------------
真正的表和执行器在一条龙仓库里：``src/sr_od/app/div_uni/m7a_port/ui_flow.py`` 的
``EXIT`` 表 —— 本文件只做「导入 → 调用 → 翻译结果」，不再自己写 ESC/点击逻辑：

    in_run   → ESC → pause → 点「暂离」 → world    （保留进度，绝不「结束并结算」）
    du_home  → ESC → world                          （大厅）
    guide / menu / fenxiang → ESC → world

用法：
    from du_leave import leave_if_in_div_uni
    ok, msg = leave_if_in_div_uni()          # 不在差分宇宙里 ≈ 立刻返回 True
    ok, msg = leave_if_in_div_uni(dry=True)  # 只体检（表自检 + 当前状态）
"""
from __future__ import annotations

import os
import sys

# 本机控制台是 GBK：不设 errors=replace，打印 ✅/❌ 会 UnicodeEncodeError 崩掉整次运行
for _st in (sys.stdout, sys.stderr):
    try:
        _st.reconfigure(errors="replace")
    except Exception:                                    # noqa: BLE001
        pass

#: 一条龙仓库根（本文件在 <root>\tools\ 下）
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _log(msg: str) -> None:
    print(f"  [du_leave] {msg}", flush=True)


def leave_if_in_div_uni(ctx=None, *, dry: bool = False) -> tuple[bool, str]:
    """退到主世界。返回 ``(是否成功, 说明)``。

    :param ctx: 旧签名兼容用（表驱动不需要 ctx，传了也不用）
    :param dry: True = 只做表自检 + 判当前状态，不发任何输入
    """
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    src = os.path.join(REPO, "src")
    if src not in sys.path:
        sys.path.insert(0, src)

    try:
        from sr_od.app.div_uni.m7a_port import ui_flow as F
    except Exception as e:                               # noqa: BLE001
        return False, f"导入 ui_flow 失败：{type(e).__name__}: {e}"

    if dry:
        bad = F.self_check()
        st = F.detect_state()
        return (not bad), f"dry-run：当前状态={st}｜表自检={'通过' if not bad else bad}"

    ok, state = F.leave_to_world()
    return bool(ok), ("已回主世界" if ok else f"暂离失败：{state}")


def main() -> int:
    dry = "--dry-run" in sys.argv
    ok, msg = leave_if_in_div_uni(dry=dry)
    _log(("✅ " if ok else "❌ ") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
