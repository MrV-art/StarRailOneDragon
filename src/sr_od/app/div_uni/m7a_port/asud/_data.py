# 数据根解析：ASU 原码里用 "actions/xxx.csv" 这种**相对 CWD** 的路径。
#
# 我们不去改每个调用点，而是在 read_csv / load_actions 入口把相对路径解析到
# <repo>/assets/m7a/asud/<相对路径>（构建脚本会把 ASU 的 actions/ 复制过去）。

from __future__ import annotations

from pathlib import Path

DATA_ROOT = (Path(__file__).resolve().parents[6] / "assets" / "m7a" / "asud")


def resolve(path) -> str:
    p = Path(str(path))
    if p.is_absolute():
        return str(p)
    return str(DATA_ROOT / p)
