#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""game_resolution —— 读写星铁的分辨率设置（注册表），自动化前切成 1920x1080、跑完恢复。

为什么需要
----------
2026-11-24 实机查明：我们的识别资源是 **1080p 形态**的（M7A 的 `ui_profile: pc_1080`）。
游戏在 **4K** 时 HUD 小模板会整体失效（实测 `stage.png` 在 4K 归一化帧上任何尺度最高 0.597，
而 1080p 原生帧是 1.000），于是"看不见敌人/门/F 提示"。
M7A 的做法是任务前把游戏改成 profile 分辨率、任务后恢复
（`auto_set_resolution_enable` + `StarRailController` + `begin/restore_temporary_graphics`）。

星铁把分辨率存在注册表（照 M7A `utils/registry/star_rail_setting.py`）：
    键：HKCU\\SOFTWARE\\miHoYo\\崩坏：星穹铁道            （国服）
        HKCU\\SOFTWARE\\Cognosphere\\Star Rail            （国际服）
    值：GraphicsSettings_PCResolution_h431323223       （REG_BINARY，内容为 JSON + NUL）
    形如 {"width": 1920, "height": 1080, "isFullScreen": false}

⚠️ 这是**改游戏设置**（写注册表）。按本机约定（AGENTS：系统/软件设置改动先给方案），
   本工具默认**只读**；只有显式 `--set` / `--restore` 才会写，且会先把原值存到
   `debug/game_resolution_backup.json` 便于恢复。

用法::

    python tools\\game_resolution.py --get                 # 只读：打印当前分辨率设置
    python tools\\game_resolution.py --set 1920 1080       # 写：切成 1080p 窗口化（会先备份）
    python tools\\game_resolution.py --restore             # 写：恢复到备份的值
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT = Path(__file__).resolve().parents[1]
BACKUP = PROJECT / "debug" / "game_resolution_backup.json"

CN_KEY = r"SOFTWARE\miHoYo\崩坏：星穹铁道"
OS_KEY = r"SOFTWARE\Cognosphere\Star Rail"
VALUE_NAME = "GraphicsSettings_PCResolution_h431323223"


def _open_key(path: str, writable: bool = False):
    import winreg
    access = winreg.KEY_READ | (winreg.KEY_WRITE if writable else 0)
    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, access)


def find_key() -> str | None:
    """返回实际存在的注册表键（国服优先）。"""
    for path in (CN_KEY, OS_KEY):
        try:
            _open_key(path).Close()
            return path
        except FileNotFoundError:
            continue
        except OSError:
            continue
    return None


def read_current(key: str | None = None):
    """读当前分辨率设置，返回 (dict, raw_bytes) 或 (None, None)。"""
    import winreg

    key = key or find_key()
    if not key:
        return None, None
    try:
        with _open_key(key) as k:
            raw, _type = winreg.QueryValueEx(k, VALUE_NAME)
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, None
    if not isinstance(raw, (bytes, bytearray)):
        return None, None
    text = bytes(raw).decode("utf-8", errors="replace").strip("\x00")
    try:
        return json.loads(text), bytes(raw)
    except json.JSONDecodeError:
        return None, bytes(raw)


def write_resolution(width: int, height: int, fullscreen: bool, key: str | None = None) -> bool:
    import winreg

    key = key or find_key()
    if not key:
        print("✗ 找不到星铁注册表键（游戏未安装或从未运行过）")
        return False
    data = (json.dumps({"width": width, "height": height, "isFullScreen": fullscreen}) + "\x00").encode("utf-8")
    with _open_key(key, writable=True) as k:
        winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_BINARY, data)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="读写星铁分辨率设置（默认只读）")
    ap.add_argument("--get", action="store_true", help="只读：打印当前设置")
    ap.add_argument("--set", nargs=2, type=int, metavar=("W", "H"), help="写入分辨率（会先备份）")
    ap.add_argument("--fullscreen", action="store_true", help="配合 --set：全屏（默认窗口化）")
    ap.add_argument("--restore", action="store_true", help="恢复备份的分辨率")
    args = ap.parse_args()

    key = find_key()
    current, raw = read_current(key)
    print(f"注册表键：{key or '（未找到）'}")
    print(f"当前值  ：{current if current else raw!r}")

    if args.get or (not args.set and not args.restore):
        return 0 if current else 1

    if not current:
        print("✗ 读不到当前值，不敢覆盖（避免把设置写坏）")
        return 2

    if args.restore:
        # ★ 2026-11-25 09:08 踩到的 bug：原实现"先备份当前值再恢复"，于是
        #   `--restore` 会把备份覆盖成**当前**值（1080p），再"恢复"成 1080p —— 等于没恢复，
        #   而且把真正的原值（4K）冲掉了。恢复路径**绝不能写备份**。
        if not BACKUP.is_file():
            print(f"✗ 备份文件不存在：{BACKUP}（无法恢复；请用 --set 显式指定原分辨率）")
            return 4
        backup = json.loads(BACKUP.read_text(encoding="utf-8"))
        v = backup.get("value") or {}
        if not v.get("width"):
            print(f"✗ 备份内容不可用：{backup}")
            return 4
        ok = write_resolution(int(v["width"]), int(v["height"]), bool(v.get("isFullScreen", False)),
                              backup.get("key") or key)
        print(f"恢复 {v['width']}x{v['height']} 全屏={v.get('isFullScreen')} → {'成功' if ok else '失败'}")
        print("提示：游戏需要**重启**才会应用该分辨率")
        return 0 if ok else 3

    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    # 只在**还没有备份**时写，避免把真正的原值冲掉（同一次踩坑的第二重保护）
    if not BACKUP.is_file():
        BACKUP.write_text(json.dumps({"key": key, "value": current}), encoding="utf-8")
        print(f"已备份原值 → {BACKUP}")
    else:
        print(f"备份已存在，保留不动 → {BACKUP}")

    w, h = args.set
    ok = write_resolution(w, h, args.fullscreen, key)
    print(f"写入 {w}x{h} 全屏={args.fullscreen} → {'成功' if ok else '失败'}")
    print("提示：游戏需要**重启**才会应用该分辨率（星铁在启动时读取注册表）")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
